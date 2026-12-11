"""Building evidence references from claims (shared by judge and verifier)."""

from __future__ import annotations

from typing import Callable, Hashable

from backend.models.schemas import Claim, EvidenceRef, Finding

#: Types that assert a real disagreement, and so may be merged together.
HARD_TYPES = frozenset({"DIRECT", "NUMERIC"})


def evidence_for(claims: list[Claim]) -> list[EvidenceRef]:
    """One evidence reference per claim, in a stable order."""
    return [
        EvidenceRef(
            claim_id=c.claim_id,
            doc_id=c.doc_id,
            quote=c.quote,
            paragraph_index=c.paragraph_index,
            char_start=c.char_start,
            char_end=c.char_end,
        )
        for c in sorted(claims, key=lambda c: (c.doc_id, c.paragraph_index, c.char_start or 0))
    ]


def clamp_confidence(value: float | None) -> float:
    """Models occasionally emit 1.2 or -0.1; confidence is always within [0, 1]."""
    if value is None:
        return 0.0
    return max(0.0, min(1.0, float(value)))


def periods(claims: list[Claim]) -> frozenset[str]:
    """The time frames a set of claims is about, normalised for comparison.

    Part of every merge key: two clashes about different periods ("2027" vs
    "end-2026") are two findings even when they share sources or paragraphs.
    An unstated period is its own value ("").
    """
    return frozenset(" ".join((c.time_ref or "").lower().split()) for c in claims)


def merge_findings(
    findings: list[Finding],
    claims: dict[str, Claim],
    key: Callable[[Finding], Hashable | None],
) -> list[Finding]:
    """Fold findings that share a ``key`` into the first one; ``None`` = never merge.

    The more confident finding leads (its type, status and reason are kept);
    ties keep the earlier one. Claims and evidence are combined, and the merged
    finding keeps the first finding's id and position.
    """
    merged: list[Finding] = []
    index: dict[Hashable, int] = {}
    for finding in findings:
        k = key(finding)
        if k is None or k not in index:
            if k is not None:
                index[k] = len(merged)
            merged.append(finding)
            continue

        slot = index[k]
        lead, other = merged[slot], finding
        if other.confidence > lead.confidence:
            lead, other = other.model_copy(update={"finding_id": lead.finding_id}), lead
        claim_ids = list(dict.fromkeys(lead.claim_ids + other.claim_ids))
        merged[slot] = lead.model_copy(
            update={
                "claim_ids": claim_ids,
                "evidence": evidence_for([claims[i] for i in claim_ids if i in claims]),
                "rationale": f"{lead.rationale} Also: {other.rationale}",
            }
        )
    return merged
