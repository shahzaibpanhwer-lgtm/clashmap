"""Scoring pipeline output against ``answer_key.json``.

Definitions, stated once so the numbers on the demo slide mean something:

* An **asserted contradiction** is a CONTRADICTION finding typed DIRECT or
  NUMERIC. TEMPORAL and CONDITIONAL are explicitly *not* true contradictions --
  the system is saying "this differs, and here is why" -- so they are not
  counted as asserting one.
* **Before verifier** uses the judge's type and ignores verifier status.
  **After verifier** additionally drops anything REJECTED or DOWNGRADED. A
  finding the verifier could not check (NOT_CHECKED) still counts as asserted,
  because the UI shows it.
* A finding **matches** a ground-truth entry when its claims' quotes contain
  the entry's match phrases in at least two of the entry's documents (one, for
  a single-document entry). Matching is phrase-based so it does not depend on
  how the model happened to word a subject.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.ingest.chunker import fold
from backend.models.schemas import AnalysisResult, Claim, Finding

TRUE_TYPES = ("DIRECT", "NUMERIC")
RULED_OUT = ("REJECTED", "DOWNGRADED")


# --------------------------------------------------------------------------
# matching
# --------------------------------------------------------------------------


def matches(finding: Finding, entry: dict[str, Any], claims: dict[str, Claim]) -> bool:
    """True if ``finding`` is evidence for ground-truth ``entry``."""
    texts: dict[str, list[str]] = {}
    for claim_id in finding.claim_ids:
        claim = claims.get(claim_id)
        if claim:
            texts.setdefault(claim.doc_id, []).append(fold(f"{claim.quote} {claim.text}"))

    phrases: dict[str, list[str]] = entry["match_phrases"]
    hit = [
        doc_id
        for doc_id, wanted in phrases.items()
        if any(fold(p) in t for p in wanted for t in texts.get(doc_id, []))
    ]
    return len(hit) >= (1 if len(phrases) == 1 else 2)


def asserted_before(f: Finding) -> bool:
    return f.kind == "CONTRADICTION" and (f.original_contradiction_type or f.contradiction_type) in TRUE_TYPES


def asserted_after(f: Finding) -> bool:
    return (
        f.kind == "CONTRADICTION"
        and f.contradiction_type in TRUE_TYPES
        and f.verifier_status not in RULED_OUT
    )


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------


@dataclass
class PRF:
    true_positives: int = 0
    asserted: int = 0
    expected: int = 0
    found: int = 0

    @property
    def false_positives(self) -> int:
        return self.asserted - self.true_positives

    @property
    def precision(self) -> float:
        return self.true_positives / self.asserted if self.asserted else 0.0

    @property
    def recall(self) -> float:
        return self.found / self.expected if self.expected else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0


@dataclass
class EntryOutcome:
    gt_id: str
    kind: str
    expected_type: str | None
    subject: str
    passed: bool
    how: str


@dataclass
class EvalReport:
    before: PRF
    after: PRF
    candidates: int
    statuses: dict[str, int]
    contradictions: list[EntryOutcome] = field(default_factory=list)
    traps: list[EntryOutcome] = field(default_factory=list)
    consensus: list[EntryOutcome] = field(default_factory=list)
    unique: list[EntryOutcome] = field(default_factory=list)
    type_correct: int = 0
    type_checked: int = 0
    wrongly_removed: list[str] = field(default_factory=list)

    @property
    def false_positives_removed(self) -> int:
        return self.before.false_positives - self.after.false_positives

    @property
    def traps_passed(self) -> int:
        return sum(1 for t in self.traps if t.passed)


def evaluate(result: AnalysisResult, key: dict[str, Any]) -> EvalReport:
    """Score one ``AnalysisResult`` against the answer key."""
    claims = {c.claim_id: c for c in result.claims}
    entries = key["expected_findings"]
    true_entries = [e for e in entries if e.get("is_true_contradiction")]
    trap_entries = [
        e for e in entries
        if not e.get("is_true_contradiction")
        and (e["kind"] == "CONTRADICTION" or e.get("must_not_be_contradiction"))
    ]

    candidates = [f for f in result.findings if f.kind == "CONTRADICTION"]
    statuses: dict[str, int] = {}
    for f in candidates:
        statuses[f.verifier_status] = statuses.get(f.verifier_status, 0) + 1

    def prf(selected: list[Finding]) -> PRF:
        tp = sum(1 for f in selected if any(matches(f, e, claims) for e in true_entries))
        found = sum(1 for e in true_entries if any(matches(f, e, claims) for f in selected))
        return PRF(true_positives=tp, asserted=len(selected), expected=len(true_entries), found=found)

    before_set = [f for f in candidates if asserted_before(f)]
    after_set = [f for f in candidates if asserted_after(f)]
    report = EvalReport(
        before=prf(before_set),
        after=prf(after_set),
        candidates=len(candidates),
        statuses=statuses,
    )

    # -- true contradictions: found, kept, typed correctly ----------------
    for e in true_entries:
        hits = [f for f in candidates if matches(f, e, claims)]
        kept = [f for f in hits if asserted_after(f)]
        if kept:
            typed = kept[0].contradiction_type
            report.type_checked += 1
            report.type_correct += typed == e["contradiction_type"]
            status = kept[0].verifier_status
            how = (
                f"{'confirmed' if status == 'CONFIRMED' else 'shown, unverified'} as {typed}"
                + ("" if typed == e["contradiction_type"] else f" (expected {e['contradiction_type']})")
            )
        elif hits:
            report.wrongly_removed.append(e["gt_id"])
            how = f"found, but verifier ruled it {hits[0].verifier_status} ({hits[0].contradiction_type})"
        else:
            how = "never flagged"
        report.contradictions.append(
            EntryOutcome(e["gt_id"], e["kind"], e["contradiction_type"], e["subject"], bool(kept), how)
        )

    # -- traps: must not survive as asserted contradictions ---------------
    for e in trap_entries:
        hits = [f for f in candidates if matches(f, e, claims)]
        survived = [f for f in hits if asserted_after(f)]
        if survived:
            how = f"SHOWN AS {survived[0].contradiction_type} ({survived[0].verifier_status})"
        elif not hits:
            how = "never flagged as a contradiction"
        else:
            f = hits[0]
            judged = f.original_contradiction_type or f.contradiction_type
            if f.verifier_status == "NOT_CHECKED":
                how = f"judge typed it {judged} itself"
            else:
                det = " (deterministically)" if "normalized" in (f.verifier_reason or "") else ""
                how = f"judge said {judged}; verifier {f.verifier_status}{det} -> {f.contradiction_type}"
        report.traps.append(
            EntryOutcome(e["gt_id"], e["kind"], e.get("contradiction_type"), e["subject"], not survived, how)
        )

    # -- consensus and unique: recall only ---------------------------------
    for e in entries:
        if e["kind"] == "CONSENSUS" and not e.get("must_not_be_contradiction"):
            hit = any(f.kind == "CONSENSUS" and matches(f, e, claims) for f in result.findings)
            report.consensus.append(EntryOutcome(e["gt_id"], "CONSENSUS", None, e["subject"], hit, "found" if hit else "missed"))
        elif e["kind"] == "UNIQUE":
            hit = any(f.kind == "UNIQUE" and matches(f, e, claims) for f in result.findings)
            report.unique.append(EntryOutcome(e["gt_id"], "UNIQUE", None, e["subject"], hit, "found" if hit else "missed"))

    return report
