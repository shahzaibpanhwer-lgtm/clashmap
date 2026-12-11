"""Aligner agent: group claims from different documents about the same subject.

The naive approach is to ask the model about every pair of claims, which is
O(n^2) LLM calls and does not survive contact with a real corpus. Instead:

1. Embed every claim once.
2. **Block**: for each claim, keep only its top-k nearest neighbours *in other
   documents*, above a similarity threshold.
3. Cluster those surviving edges with average linkage (single linkage lets
   unrelated subjects chain together through one shared neighbour).
4. Ask the model to confirm only the clusters that result.

For 40 claims that is roughly 60 confirmations instead of 780 blind pairs, and
the ratio improves as the corpus grows -- which is the scalability story.
"""

from __future__ import annotations

import logging
import re

import numpy as np
from pydantic import BaseModel, Field

from backend.agents.base import Agent, RunContext, render_prompt
from backend.models.schemas import Claim, ClaimGroup

logger = logging.getLogger("clashmap.aligner")

#: Similarity thresholds for the fallback embedding model and for word
#: overlap, set the way ALIGN_SIMILARITY_THRESHOLD was: on the claims of saved
#: runs, low enough to keep nearly every pair the aligner later confirmed.
EMBEDDING_THRESHOLDS: dict[str, float] = {"gemini-embedding-001": 0.75}
LEXICAL_THRESHOLD = 0.20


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

        vectors, threshold = self.embed_claims(data, ctx)
        edges = self.candidate_edges(data, vectors, ctx, threshold)
        components = self.components(vectors, edges, threshold)

        blind_pairs = len(data) * (len(data) - 1) // 2
        multi = [c for c in components if len(c) > 1]
        ctx.step.detail(
            claims=len(data),
            pairs_if_blind=blind_pairs,
            pairs_considered=len(edges),
            groups_proposed=len(multi),
        )

        stats = _new_stats()
        groups = self.confirm(data, components, vectors, ctx, stats=stats)
        ctx.step.detail(
            groups_confirmed=stats["groups_confirmed"],
            groups_rejected=stats["groups_rejected"],
            claims_excluded=stats["claims_excluded"],
            reclustered_rounds=stats["reclustered_rounds"],
            singletons=sum(1 for g in groups if len(g.claim_ids) == 1),
        )
        ctx.step.set_outputs(len(groups))
        return groups

    # -- step 1: embed -----------------------------------------------------

    @staticmethod
    def embed_claims(claims: list[Claim], ctx: RunContext) -> tuple[np.ndarray, float]:
        """Embed "subject: text", which aligns better than text alone.

        Returns the vectors and the similarity threshold that suits them. When
        no embedding model can be reached (every daily quota spent), the claims
        are compared by their words instead, so the analysis still finishes;
        the trace says so.
        """
        texts = [f"{c.subject}: {c.text}" for c in claims]
        try:
            vectors = np.array(ctx.provider.embed(texts), dtype=float)
        except Exception as exc:  # noqa: BLE001 - degrade, do not fail the run
            logger.warning("embedding failed (%s); comparing claims by their words", exc)
            ctx.step.detail(embedding="word overlap (no embedding model available)")
            return lexical_vectors(texts), LEXICAL_THRESHOLD
        used = getattr(ctx.provider, "last_embed_model", None) or ctx.settings.embedding_model
        ctx.step.detail(embedding=used)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        threshold = EMBEDDING_THRESHOLDS.get(used, ctx.settings.align_similarity_threshold)
        if used == ctx.settings.embedding_model:
            threshold = ctx.settings.align_similarity_threshold
        return vectors / np.where(norms == 0, 1.0, norms), threshold

    # -- step 2: block -----------------------------------------------------

    def candidate_edges(
        self, claims: list[Claim], vectors: np.ndarray, ctx: RunContext,
        threshold: float | None = None,
    ) -> list[tuple[int, int, float]]:
        """Top-k cross-document neighbours above the similarity threshold."""
        if threshold is None:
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

    #: How many times claims ejected from a group may be re-clustered and
    #: re-confirmed. One round recovers genuine pairs that were merged into the
    #: wrong neighbourhood; beyond that, returns diminish and calls add up.
    MAX_RECLUSTER_DEPTH = 1

    def confirm(
        self,
        claims: list[Claim],
        components: list[list[int]],
        vectors: np.ndarray,
        ctx: RunContext,
        depth: int = 0,
        stats: dict[str, int] | None = None,
    ) -> list[ClaimGroup]:
        """Ask the model to confirm every multi-claim group.

        Nothing reaches the judge on embedding similarity alone: a group is
        either confirmed by the model here, or broken back into singletons.
        """
        stats = stats if stats is not None else _new_stats()
        groups: list[ClaimGroup] = []

        for members in sorted(components, key=lambda m: m[0]):
            index = stats["next_index"]
            stats["next_index"] += 1

            if len(members) == 1:
                groups.append(_singleton(claims[members[0]], index))
                continue

            member_claims = [claims[i] for i in members]
            decision = self._ask(member_claims, ctx)

            if decision is None or not decision.same_subject:
                if decision is not None:
                    stats["groups_rejected"] += 1
                groups.extend(
                    self._recluster(
                        claims, members, vectors, ctx, depth, stats, rejected=True
                    )
                )
                continue

            dropped = set(decision.excluded_claim_ids)
            keep = [i for i in members if claims[i].claim_id not in dropped]
            # Never let an over-eager exclusion destroy the group.
            if len(keep) < 2 or len({claims[i].doc_id for i in keep}) < 2:
                keep = members

            stats["groups_confirmed"] += 1
            stats["claims_excluded"] += len(members) - len(keep)
            groups.append(
                ClaimGroup(
                    group_id=f"g{index:02d}",
                    claim_ids=[claims[i].claim_id for i in keep],
                    subject=decision.subject.strip().lower()
                    or _fallback_subject([claims[i] for i in keep]),
                    similarity=_mean_similarity(vectors, keep),
                    confirmed_by_llm=True,
                )
            )

            # Claims ejected from a group are re-clustered among THEMSELVES:
            # two claims ejected together are often a genuine pair that was
            # merged into the wrong neighbourhood.
            leftover = [i for i in members if i not in keep]
            groups.extend(self._recluster(claims, leftover, vectors, ctx, depth, stats))

        return groups

    def _recluster(
        self,
        claims: list[Claim],
        indices: list[int],
        vectors: np.ndarray,
        ctx: RunContext,
        depth: int,
        stats: dict[str, int],
        rejected: bool = False,
    ) -> list[ClaimGroup]:
        """Re-cluster claims that fell out of a group, then re-confirm them.

        ``rejected`` means ``indices`` is a group the model just refused as a
        whole, as opposed to the leftovers ejected from a group it accepted.
        """

        def singletons() -> list[ClaimGroup]:
            out = []
            for i in indices:
                out.append(_singleton(claims[i], stats["next_index"]))
                stats["next_index"] += 1
            return out

        if len(indices) < 2 or depth >= self.MAX_RECLUSTER_DEPTH:
            return singletons()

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
            return singletons()

        wanted = set(indices)
        sub_components = [
            [i for i in members if i in wanted]
            for members in self.components(vectors, sub_edges, threshold)
        ]
        sub_components = [m for m in sub_components if m]

        # Re-asking about the exact group the model just rejected is a wasted
        # call with a known answer. (Leftovers from an accepted group are a
        # different case: they have never been asked about on their own.)
        if rejected and any(set(m) == wanted for m in sub_components):
            return singletons()

        stats["reclustered_rounds"] += 1
        return self.confirm(claims, sub_components, vectors, ctx, depth + 1, stats)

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
        ctx.step.record_usage(result.usage)
        return result.data


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _new_stats() -> dict[str, int]:
    return {
        "next_index": 0,
        "groups_confirmed": 0,
        "groups_rejected": 0,
        "claims_excluded": 0,
        "reclustered_rounds": 0,
    }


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


# --------------------------------------------------------------------------
# Offline fallback: when no embedding model can be reached
# --------------------------------------------------------------------------

_TOKEN = re.compile(r"[a-z][a-z0-9]+")
_STOP = frozenset(
    """the and for with from into over under that this these those will would could should
    our its their our has have had was were are been being than then also more most less
    which while where when what who whom about after before during through between across
    per not but can may might such some any each other only very much many we they it in on
    of to by at as an or be is a""".split()
)


def _tokens(text: str) -> list[str]:
    words = [w for w in _TOKEN.findall(text.lower()) if w not in _STOP and not w.isdigit()]
    words = [w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in words]
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]


def lexical_vectors(texts: list[str]) -> np.ndarray:
    """TF-IDF vectors of "subject: text", L2-normalised. No network, no model.

    Used only when every embedding model is out of quota, so an analysis still
    finishes. The subject is counted twice: it is the field the extractor writes
    to make two documents' claims about one thing look alike.
    """
    docs = []
    for t in texts:
        subject, _, rest = t.partition(":")
        docs.append(_tokens(subject) * 2 + _tokens(rest))
    vocab: dict[str, int] = {}
    for d in docs:
        for w in set(d):
            vocab.setdefault(w, len(vocab))
    if not vocab:
        return np.zeros((len(texts), 1))
    df = np.zeros(len(vocab))
    for d in docs:
        for w in set(d):
            df[vocab[w]] += 1
    idf = np.log((1 + len(docs)) / (1 + df)) + 1.0
    matrix = np.zeros((len(docs), len(vocab)))
    for i, d in enumerate(docs):
        for w in d:
            matrix[i, vocab[w]] += 1.0
    matrix = np.log1p(matrix) * idf
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1.0, norms)
