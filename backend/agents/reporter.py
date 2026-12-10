"""Reporter agent: executive summary, ranked takeaways, and the source matrix.

"From verified results only" is enforced in code, not just asked for in the
prompt: the model sees no rejected finding, and any takeaway that cites an id
that is not a live finding loses that citation. A takeaway left with no
evidence is dropped. The matrix is built deterministically: it is a view of
the findings, and nothing about it needs a model.

The reporter never fails a run. If the model is unavailable the report is
written from the findings in plain sentences, and a warning says so.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from backend.agents.base import Agent, RunContext, render_prompt
from backend.agents.evidence import clamp_confidence
from backend.models.schemas import (
    AnalysisResult,
    Finding,
    MatrixRow,
    MatrixVerdict,
    Takeaway,
)

logger = logging.getLogger("clashmap.reporter")

MAX_TAKEAWAYS = 6

#: Matrix order: what an analyst needs first.
VERDICT_ORDER: tuple[MatrixVerdict, ...] = (
    "contradiction",
    "explained",
    "consensus",
    "unique",
    "rejected",
)


class DraftTakeaway(BaseModel):
    text: str = Field(description="One actionable sentence.")
    finding_ids: list[str] = Field(description="Ids of the findings it rests on.")
    importance: float = Field(description="0 to 1.")


class ReporterOutput(BaseModel):
    executive_summary: str = Field(description="3 to 5 sentences.")
    takeaways: list[DraftTakeaway] = Field(description="3 to 6, most important first.")


@dataclass
class Report:
    executive_summary: str
    takeaways: list[Takeaway]
    matrix: list[MatrixRow]
    used_fallback: bool = False
    warnings: list[str] = field(default_factory=list)


def verdict_of(finding: Finding) -> MatrixVerdict:
    if finding.kind == "UNIQUE":
        return "unique"
    if finding.kind == "CONSENSUS":
        return "consensus"
    if finding.verifier_status == "REJECTED":
        return "rejected"
    if finding.verifier_status == "DOWNGRADED":
        return "explained"
    return "contradiction"


class ReporterAgent(Agent[AnalysisResult, Report]):
    """Writes the report from a verified ``AnalysisResult``."""

    name = "reporter"
    model_setting = "reporter_model"

    def run(self, data: AnalysisResult, ctx: RunContext) -> Report:
        matrix = build_matrix(data)
        ctx.step.set_inputs(len(data.findings))

        model = self.model_for(ctx)
        ctx.step.set_model(model)
        try:
            result = ctx.provider.generate_structured(
                prompt=self.build_prompt(data), schema=ReporterOutput, model=model
            )
        except Exception as exc:  # noqa: BLE001 - the report must still exist
            logger.warning("reporter model failed, writing plain report: %s", exc)
            ctx.step.detail(fallback=1)
            return self.fallback(data, matrix, reason=type(exc).__name__)

        ctx.step.record_usage(result.usage)
        takeaways, dropped = self.ground(result.data.takeaways, data)
        summary = result.data.executive_summary.strip()
        if not summary or not takeaways:
            ctx.step.detail(fallback=1, citations_dropped=dropped)
            return self.fallback(data, matrix, reason="empty or ungrounded output")

        added = self.cover_contradictions(takeaways, data)
        ctx.step.detail(
            takeaways=len(takeaways), citations_dropped=dropped, contradictions_added=added
        )
        return Report(executive_summary=summary, takeaways=takeaways, matrix=matrix)

    # -- prompt --------------------------------------------------------------

    @staticmethod
    def build_prompt(result: AnalysisResult) -> str:
        names = {d.doc_id: d.source_name or d.title for d in result.documents}
        claims = {c.claim_id: c for c in result.claims}

        def render(f: Finding) -> str:
            head = f"- [{f.finding_id}] {f.subject}"
            if f.kind == "CONTRADICTION":
                head += f" ({f.contradiction_type}"
                head += ", UNVERIFIED)" if f.verifier_status == "NOT_CHECKED" else ")"
            lines = [head]
            for cid in f.claim_ids:
                c = claims.get(cid)
                if c is not None:
                    lines.append(f'    {names.get(c.doc_id, c.doc_id)}: "{c.quote}"')
            why = f.verifier_reason or f.rationale
            if why:
                lines.append(f"    Why: {why}")
            return "\n".join(lines)

        buckets: dict[str, list[str]] = {v: [] for v in VERDICT_ORDER}
        for f in result.findings:
            buckets[verdict_of(f)].append(render(f))

        def section(v: str) -> str:
            return "\n".join(buckets[v]) or "(none)"

        rejected = len(buckets["rejected"])
        rejected_note = (
            f"({rejected} apparent disagreement(s) were checked and found not to be "
            "real; they are omitted and must not be mentioned as disagreements.)"
            if rejected
            else ""
        )
        sources = "\n".join(
            f"- {d.source_name or d.title} ({d.doc_id}), published "
            f"{d.published or 'date not stated'}"
            for d in result.documents
        )
        return render_prompt(
            "reporter.v1",
            sources=sources,
            contradictions=section("contradiction"),
            explained=section("explained"),
            consensus=section("consensus"),
            unique=section("unique"),
            rejected_note=rejected_note,
        )

    # -- grounding -----------------------------------------------------------

    @staticmethod
    def ground(
        drafts: list[DraftTakeaway], result: AnalysisResult
    ) -> tuple[list[Takeaway], int]:
        """Keep only citations of live findings; drop takeaways left with none."""
        live = {f.finding_id for f in result.findings if f.is_live}
        takeaways: list[Takeaway] = []
        dropped = 0
        for draft in drafts:
            ids = [i for i in dict.fromkeys(draft.finding_ids) if i in live]
            dropped += len(set(draft.finding_ids)) - len(ids)
            text = draft.text.strip()
            if not ids or not text:
                continue
            takeaways.append(
                Takeaway(
                    takeaway_id=f"t{len(takeaways) + 1}",
                    text=text,
                    rank=len(takeaways) + 1,
                    importance=clamp_confidence(draft.importance),
                    finding_ids=ids,
                )
            )
            if len(takeaways) == MAX_TAKEAWAYS:
                break
        return takeaways, dropped

    @staticmethod
    def cover_contradictions(takeaways: list[Takeaway], result: AnalysisResult) -> int:
        """Append a plain takeaway for any genuine contradiction the model skipped.

        Hiding a disagreement is the one omission this product cannot make, so
        it is guaranteed here rather than only requested in the prompt.
        """
        cited = {i for t in takeaways for i in t.finding_ids}
        names = {d.doc_id: d.source_name or d.title for d in result.documents}
        added = 0
        for f in sorted(result.findings, key=lambda f: -f.confidence):
            if verdict_of(f) != "contradiction" or f.finding_id in cited:
                continue
            docs = dict.fromkeys(e.doc_id for e in f.evidence)
            text = (
                f"Sources disagree on {f.subject} "
                f"({' vs '.join(names.get(d, d) for d in docs)})"
            )
            text += " - unverified." if f.verifier_status == "NOT_CHECKED" else "."
            takeaways.append(Takeaway(
                takeaway_id=f"t{len(takeaways) + 1}", text=text, rank=len(takeaways) + 1,
                importance=clamp_confidence(f.confidence), finding_ids=[f.finding_id],
            ))
            added += 1
        return added

    # -- fallback ------------------------------------------------------------

    @staticmethod
    def fallback(result: AnalysisResult, matrix: list[MatrixRow], reason: str) -> Report:
        """A plain, correct report written from the findings alone."""
        names = {d.doc_id: d.source_name or d.title for d in result.documents}
        by_verdict: dict[str, list[Finding]] = {v: [] for v in VERDICT_ORDER}
        for f in result.findings:
            by_verdict[verdict_of(f)].append(f)
        clashes = sorted(by_verdict["contradiction"], key=lambda f: -f.confidence)
        agreed = _one_per_subject(
            sorted(by_verdict["consensus"], key=lambda f: -f.confidence)
        )

        def sources_of(f: Finding) -> str:
            docs = dict.fromkeys(e.doc_id for e in f.evidence)
            return " vs ".join(names.get(d, d) for d in docs)

        parts = [f"{len(result.documents)} sources compared: {', '.join(names.values())}."]
        if clashes:
            parts.append(
                f"They genuinely disagree on {len(clashes)} point(s): "
                + "; ".join(f.subject for f in clashes) + "."
            )
        else:
            parts.append("No genuine disagreement survived verification.")
        explained = by_verdict["explained"]
        if explained:
            parts.append(
                f"{len(explained)} apparent difference(s) are explained by timing or "
                "stated conditions."
            )
        if agreed:
            parts.append("They agree on " + "; ".join(f.subject for f in agreed[:3]) + ".")

        takeaways: list[Takeaway] = []
        for f in clashes[:4]:
            text = f"Sources disagree on {f.subject} ({sources_of(f)})"
            text += " - unverified." if f.verifier_status == "NOT_CHECKED" else "."
            takeaways.append(Takeaway(
                takeaway_id=f"t{len(takeaways) + 1}", text=text, rank=len(takeaways) + 1,
                importance=clamp_confidence(f.confidence), finding_ids=[f.finding_id],
            ))
        for f in agreed[: MAX_TAKEAWAYS - len(takeaways)]:
            takeaways.append(Takeaway(
                takeaway_id=f"t{len(takeaways) + 1}",
                text=f"Sources agree on {f.subject}.", rank=len(takeaways) + 1,
                importance=clamp_confidence(f.confidence) * 0.6, finding_ids=[f.finding_id],
            ))

        return Report(
            executive_summary=" ".join(parts),
            takeaways=takeaways,
            matrix=matrix,
            used_fallback=True,
            warnings=[
                f"The summary was written without the model ({reason}); it lists "
                "the findings plainly."
            ],
        )


def _one_per_subject(findings: list[Finding]) -> list[Finding]:
    seen: set[str] = set()
    kept = []
    for f in findings:
        key = f.subject.strip().lower()
        if key not in seen:
            seen.add(key)
            kept.append(f)
    return kept


def build_matrix(result: AnalysisResult) -> list[MatrixRow]:
    """One row per finding, ordered by what matters; cells are claim ids per source."""
    claims = {c.claim_id: c for c in result.claims}
    order = {v: n for n, v in enumerate(VERDICT_ORDER)}
    findings = sorted(
        result.findings, key=lambda f: (order[verdict_of(f)], -f.confidence)
    )
    rows: list[MatrixRow] = []
    for f in findings:
        cells: dict[str, list[str]] = {}
        for cid in f.claim_ids:
            c = claims.get(cid)
            if c is not None:
                cells.setdefault(c.doc_id, []).append(cid)
        rows.append(
            MatrixRow(
                row_id=f"r{len(rows) + 1}",
                finding_id=f.finding_id,
                subject=f.subject,
                verdict=verdict_of(f),
                contradiction_type=f.contradiction_type,
                verifier_status=f.verifier_status,
                cells=cells,
            )
        )
    return rows
