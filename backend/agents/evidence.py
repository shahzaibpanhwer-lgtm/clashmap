"""Building evidence references from claims (shared by judge and verifier)."""

from __future__ import annotations

from backend.models.schemas import Claim, EvidenceRef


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
