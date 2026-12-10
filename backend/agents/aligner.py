"""Aligner agent: group claims from different documents about the same subject.

The naive approach is to ask the model about every pair of claims, which is
O(n^2) LLM calls and does not survive contact with a real corpus. Instead:

1. Embed every claim once.
2. **Block**: for each claim, keep only its top-k nearest neighbours *in other
   documents*, above a similarity threshold.
3. Union-find those surviving edges into connected components.
4. Ask the model to confirm only the components that result.

For 40 claims that is roughly 60 confirmations instead of 780 blind pairs, and
the ratio improves as the corpus grows -- which is the scalability story.
"""

from __future__ import annotations

import logging

import numpy as np
from pydantic import BaseModel, Field

from backend.agents.base import Agent, RunContext, render_prompt
from backend.models.schemas import Claim, ClaimGroup

logger = logging.getLogger("clashmap.aligner")


class AlignmentDecision(BaseModel):
    """The model's verdict on one proposed group."""

    same_subject: bool = Field(
        description="True if at least two claims answer the same question."
    )
    subject: str = Field(description="Canonical lower-case noun phrase.")
    excluded_claim_ids: list[str] = Field(
        default_factory=list, description="Claims answering a different question."
    )
    reasoning: str = Field(default="", description="One sentence.")


class UnionFind:
    """Disjoint-set over claim indices."""

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, x: int) -> int:
        while self._parent[x] != x:
            self._parent[x] = self._parent[self._parent[x]]  # path halving
            x = self._parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[max(ra, rb)] = min(ra, rb)

    def groups(self) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        for i in range(len(self._parent)):
            out.setdefault(self.find(i), []).append(i)
        return out


class AlignerAgent(Agent[list[Claim], list[ClaimGroup]]):
    """Proposes groups of claims that talk about the same thing."""

    name = "aligner"
    model_setting = "aligner_model"

    #: Beyond this, a component is too broad to be one subject; it is reported
    #: but not expanded further, to keep one bad edge from merging everything.
    MAX_GROUP = 8

    def run(self, data: list[Claim], ctx: RunContext) -> list[ClaimGroup]:
        if len(data) < 2:
            return [_singleton(c, 0) for c in data]

        ctx.step.set_model(ctx.settings.aligner_model)

        vectors = self.embed_claims(data, ctx)
        edges = self.candidate_edges(data, vectors, ctx)
        components = self.components(
            vectors, edges, ctx.settings.align_similarity_threshold
        )

        blind_pairs = len(data) * (len(data) - 1) // 2
        multi = [c for c in components if len(c) > 1]
        ctx.step.detail(
            claims=len(data),
            pairs_if_blind=blind_pairs,
            pairs_considered=len(edges),
            groups_proposed=len(multi),
        )

        groups = self.confirm(data, components, vectors, ctx)
        ctx.step.set_outputs(len(groups))
        return groups

    # -- step 1: embed -----------------------------------------------------

    @staticmethod
    def embed_claims(claims: list[Claim], ctx: RunContext) -> np.ndarray:
        """Embed "subject: text", which aligns better than text alone."""
        texts = [f"{c.subject}: {c.text}" for c in claims]
        vectors = np.array(ctx.provider.embed(texts), dtype=float)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.where(norms == 0, 1.0, norms)

    # -- step 2: block -----------------------------------------------------

    def candidate_edges(
        self, claims: list[Claim], vectors: np.ndarray, ctx: RunContext
    ) -> list[tuple[int, int, float]]:
        """Top-k cross-document neighbours above the similarity threshold."""
        threshold = ctx.settings.align_similarity_threshold
        top_k = ctx.settings.align_top_k

        similarity = vectors @ vectors.T
        np.fill_diagonal(similarity, -1.0)

        docs = [c.doc_id for c in claims]
        seen: dict[tuple[int, int], float] = {}

        for i in range(len(claims)):
            # Per *other document*, so one verbose source cannot crowd out a
            # quieter one's matching claim.
            by_doc: dict[str, list[tuple[float, int]]] = {}
            for j in range(len(claims)):
                if docs[j] == docs[i]:
                    continue
                score = float(similarity[i, j])
                if score >= threshold:
                    by_doc.setdefault(docs[j], []).append((score, j))

            for candidates in by_doc.values():
                candidates.sort(reverse=True)
                for score, j in candidates[:top_k]:
                    key = (min(i, j), max(i, j))
                    seen[key] = max(seen.get(key, 0.0), score)

        return [(a, b, s) for (a, b), s in sorted(seen.items())]

    # -- step 3: cluster ---------------------------------------------------

    def components(
        self,
        vectors: "np.ndarray",
        edges: list[tuple[int, int, float]],
        threshold: float,
    ) -> list[list[int]]:
        """Average-linkage agglomerative clustering over the candidate edges.

        Plain union-find is *single* linkage: one edge is enough to merge, so
        subjects chain. On the labelled corpus that merged mine-supply
        tonnages into the central-bank-purchase cluster via a single
        tonnage-to-tonnage edge; the model then correctly excluded them, and
        the mine-supply pair was lost as two singletons.

        Average linkage requires a component to resemble the whole of the
        other component, not just one member of it, which stops that chain.
        """
        count = len(vectors)
        similarity = vectors @ vectors.T
        members: dict[int, list[int]] = {i: [i] for i in range(count)}

        # Only component pairs joined by at least one surviving edge are ever
        # considered, so this stays bounded by the blocking step.
        linked: set[tuple[int, int]] = {(min(a, b), max(a, b)) for a, b, _ in edges}

        def score(a: int, b: int) -> float:
            left, right = members[a], members[b]
            block = similarity[np.ix_(left, right)]
            return float(block.mean())

        while True:
            best: tuple[float, int, int] | None = None
            for a, b in linked:
                if a not in members or b not in members:
                    continue
                if len(members[a]) + len(members[b]) > self.MAX_GROUP:
                    continue
                value = score(a, b)
                if value >= threshold and (best is None or value > best[0]):
                    best = (value, a, b)

            if best is None:
                break

            _, a, b = best
            members[a].extend(members[b])
            members[a].sort()
            del members[b]
            # Re-point every link that referenced the absorbed component.
            relinked: set[tuple[int, int]] = set()
            for x, y in linked:
                x = a if x == b else x
                y = a if y == b else y
                if x != y:
                    relinked.add((min(x, y), max(x, y)))
            linked = relinked

        return [sorted(group) for group in members.values()]

    # -- step 4: confirm ---------------------------------------------------

    def confirm(
        self,
        claims: list[Claim],
        components: list[list[int]],
        vectors: np.ndarray,
        ctx: RunContext,
    ) -> list[ClaimGroup]:
        """Ask the model to confirm each multi-claim group; keep singletons."""
        groups: list[ClaimGroup] = []
        excluded_total = 0
        rejected = 0

        for index, members in enumerate(sorted(components, key=lambda m: m[0])):
            if len(members) == 1:
                groups.append(_singleton(claims[members[0]], index))
                continue

            members_claims = [claims[i] for i in members]
            decision = self._ask(members_claims, ctx)

            keep = members
            subject = _fallback_subject(members_claims)
            confirmed = False

            if decision is not None and decision.same_subject:
                dropped = set(decision.excluded_claim_ids)
                remaining = [
                    i for i in members if claims[i].claim_id not in dropped
                ]
                # Never let an over-eager exclusion destroy the group.
                if len(remaining) >= 2:
                    excluded_total += len(members) - len(remaining)
                    keep = remaining
                subject = decision.subject.strip().lower() or subject
                confirmed = True
            elif decision is not None:
                rejected += 1

            if confirmed:
                groups.append(
                    ClaimGroup(
                        group_id=f"g{index:02d}",
                        claim_ids=[claims[i].claim_id for i in keep],
                        subject=subject,
                        similarity=_mean_similarity(vectors, keep),
                        confirmed_by_llm=True,
                    )
                )
                # Claims excluded from a group must be re-clustered among
                # THEMSELVES before being treated as singletons: two claims
                # ejected from the same group are often a genuine pair that
                # was merged into the wrong neighbourhood.
                leftover = [i for i in members if i not in keep]
                groups.extend(
                    self._recluster(claims, leftover, vectors, ctx, index)
                )
            else:
                groups.extend(
                    self._recluster(claims, members, vectors, ctx, index)
                )

        ctx.step.detail(
            groups_confirmed=sum(1 for g in groups if g.confirmed_by_llm),
            groups_rejected=rejected,
            claims_excluded=excluded_total,
            singletons=sum(1 for g in groups if len(g.claim_ids) == 1),
        )
        return groups

    def _recluster(
        self,
        claims: list[Claim],
        indices: list[int],
        vectors: "np.ndarray",
        ctx: RunContext,
        index: int,
    ) -> list[ClaimGroup]:
        """Re-group claims that fell out of a rejected or corrected group."""
        if len(indices) < 2:
            return [_singleton(claims[i], index) for i in indices]

        threshold = ctx.settings.align_similarity_threshold
        similarity = vectors @ vectors.T
        sub_edges = [
            (a, b, float(similarity[a, b]))
            for pos, a in enumerate(indices)
            for b in indices[pos + 1 :]
            if claims[a].doc_id != claims[b].doc_id
            and float(similarity[a, b]) >= threshold
        ]
        if not sub_edges:
            return [_singleton(claims[i], index) for i in indices]

        out: list[ClaimGroup] = []
        for sub, members in enumerate(
            self.components(vectors, sub_edges, threshold)
        ):
            members = [i for i in members if i in indices]
            if len(members) < 2:
                out.extend(_singleton(claims[i], index) for i in members)
                continue
            out.append(
                ClaimGroup(
                    group_id=f"g{index:02d}r{sub}",
                    claim_ids=[claims[i].claim_id for i in members],
                    subject=_fallback_subject([claims[i] for i in members]),
                    similarity=_mean_similarity(vectors, members),
                    confirmed_by_llm=False,
                )
            )
        return out

    def _ask(
        self, claims: list[Claim], ctx: RunContext
    ) -> AlignmentDecision | None:
        rendered = "\n\n".join(
            f"- id: {c.claim_id}\n"
            f"  document: {c.doc_id}\n"
            f"  subject: {c.subject}\n"
            f"  claim: {c.text}\n"
            f"  quote: \"{c.quote}\""
            for c in claims
        )
        prompt = render_prompt("aligner.v1", claims=rendered)
        try:
            result = ctx.provider.generate_structured(
                prompt=prompt,
                schema=AlignmentDecision,
                model=ctx.settings.aligner_model,
            )
        except Exception as exc:  # noqa: BLE001
            # Alignment is a filter, not a gate: on failure keep the group as
            # proposed rather than losing the claims entirely.
            logger.warning("alignment confirmation failed: %s", exc)
            return None
        ctx.step.record_llm_call(
            prompt_tokens=result.usage.prompt_tokens,
            output_tokens=result.usage.output_tokens,
            retries=result.usage.retries,
        )
        return result.data


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _singleton(claim: Claim, index: int) -> ClaimGroup:
    return ClaimGroup(
        group_id=f"g{index:02d}_{claim.claim_id}",
        claim_ids=[claim.claim_id],
        subject=claim.subject,
        similarity=None,
        confirmed_by_llm=False,
    )


def _fallback_subject(claims: list[Claim]) -> str:
    """Most common subject among members, used if the model gives none."""
    counts: dict[str, int] = {}
    for c in claims:
        counts[c.subject] = counts.get(c.subject, 0) + 1
    return max(counts, key=lambda s: (counts[s], -len(s)))


def _mean_similarity(vectors: np.ndarray, members: list[int]) -> float | None:
    if len(members) < 2:
        return None
    subset = vectors[members]
    similarity = subset @ subset.T
    n = len(members)
    total = float(similarity.sum() - np.trace(similarity))
    return total / (n * (n - 1))
