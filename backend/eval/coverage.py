"""Extraction coverage: did the extractor find the claims the eval needs?

Recall at the extractor is a hard ceiling on the whole pipeline -- a claim that
is never extracted cannot be aligned, judged or verified, so a contradiction
built on it is unreachable no matter how good the later agents are. This
measures that ceiling directly against ``answer_key.json``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from backend.ingest.chunker import fold
from backend.models.schemas import Claim


@dataclass
class CoverageReport:
    """Which ground-truth evidence spans the extractor actually captured.

    ``in_quote`` is the strict count: the phrase appears in a claim's quote, so
    the evidence card will show it. ``covered`` also counts phrases found only
    in a claim's text or subject -- the claim was captured, but its quote span
    does not include the phrase, which is weaker evidence.
    """

    total: int = 0
    in_quote: int = 0
    in_claim_only: list[tuple[str, str, str]] = field(default_factory=list)
    missing: list[tuple[str, str, str]] = field(default_factory=list)

    @property
    def covered(self) -> int:
        return self.in_quote + len(self.in_claim_only)

    @property
    def recall(self) -> float:
        return self.covered / self.total if self.total else 0.0

    @property
    def quote_recall(self) -> float:
        return self.in_quote / self.total if self.total else 0.0

    def render(self) -> str:
        lines = [
            f"Extraction coverage: {self.covered}/{self.total} ({self.recall:.0%}) "
            f"| in quote: {self.in_quote}/{self.total} ({self.quote_recall:.0%})"
        ]
        for gt_id, doc_id, phrase in self.in_claim_only:
            lines.append(f"  WEAK {gt_id:<7} {doc_id:<14} {phrase!r} (claim found, quote misses it)")
        for gt_id, doc_id, phrase in self.missing:
            lines.append(f"  MISS {gt_id:<7} {doc_id:<14} {phrase!r}")
        return "\n".join(lines)


def measure_coverage(
    claims: list[Claim], answer_key: dict
) -> CoverageReport:
    """Check every ground-truth match phrase against the extracted quotes."""
    quotes: dict[str, list[str]] = {}
    bodies: dict[str, list[str]] = {}
    for claim in claims:
        quotes.setdefault(claim.doc_id, []).append(fold(claim.quote))
        bodies.setdefault(claim.doc_id, []).append(
            fold(f"{claim.subject} {claim.text}")
        )

    report = CoverageReport()
    for finding in answer_key["expected_findings"]:
        for doc_id, phrases in finding["match_phrases"].items():
            for phrase in phrases:
                report.total += 1
                needle = fold(phrase)
                where = (finding["gt_id"], doc_id, phrase)
                if any(needle in q for q in quotes.get(doc_id, [])):
                    report.in_quote += 1
                elif any(needle in b for b in bodies.get(doc_id, [])):
                    report.in_claim_only.append(where)
                else:
                    report.missing.append(where)
    return report
