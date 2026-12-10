"""Verifier agent: independently re-check every candidate contradiction.

This is the project's main differentiator, and it is built so that agreeing
with the judge is not automatic. The verifier differs from the judge on four
axes at once:

* **Deterministic tools.** Figures are compared in Python after unit
  normalization. When they match, the finding is rejected without asking a
  model at all -- "1,180 tonnes" vs "1.18kt" never reaches an LLM.
* **More context.** It reads the paragraphs around each quote, where the
  conditions, caveats and "this replaces our earlier view" usually live.
* **A stronger model.**
* **A skeptical prompt,** ordered so that the explanations for an apparent
  clash (different subject, same figure, conditions, an update) are checked
  before a contradiction can be confirmed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from itertools import combinations
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from backend.agents.base import Agent, RunContext, render_prompt
from backend.agents.evidence import clamp_confidence
from backend.ingest.normalize import Comparison, relative_gap
from backend.models.schemas import (
    Claim,
    ContradictionType,
    Finding,
    IngestedDocument,
)

logger = logging.getLogger("clashmap.verifier")

TRUE_CONTRADICTIONS = ("DIRECT", "NUMERIC")
EXPLAINED_DIFFERENCES = ("TEMPORAL", "CONDITIONAL")


class VerificationTask(BaseModel):
    """A candidate contradiction plus the full documents it cites."""

    model_config = {"arbitrary_types_allowed": True}

    finding: Finding
    claims: list[Claim]
    documents: list[IngestedDocument]


class VerifierDecision(BaseModel):
    """The verifier model's ruling on one candidate."""

    status: Literal["CONFIRMED", "REJECTED", "DOWNGRADED"]
    contradiction_type: ContradictionType
    confidence: float = Field(description="0 to 1, confidence in this status.")
    reason: str = Field(description="One or two sentences for an analyst.")

    @model_validator(mode="after")
    def _status_matches_type(self) -> "VerifierDecision":
        # An inconsistent ruling is fed back to the model to fix (provider
        # self-correction) rather than silently patched here.
        if self.status == "CONFIRMED" and self.contradiction_type not in TRUE_CONTRADICTIONS:
            raise ValueError(
                f"CONFIRMED requires DIRECT or NUMERIC, got {self.contradiction_type}. "
                "If the difference is explained by time or conditions, use DOWNGRADED."
            )
        if self.status == "DOWNGRADED" and self.contradiction_type not in EXPLAINED_DIFFERENCES:
            raise ValueError(
                f"DOWNGRADED requires TEMPORAL or CONDITIONAL, got {self.contradiction_type}. "
                "If the contradiction is genuine, use CONFIRMED."
            )
        return self


@dataclass(frozen=True)
class NumericComparison:
    """A deterministic comparison of two claims' normalized figures."""

    left: Claim
    right: Claim
    result: Comparison
    gap: float


class VerifierAgent(Agent[VerificationTask, Finding]):
    """Confirms, rejects or downgrades one candidate contradiction."""

    name = "verifier"
    model_setting = "verifier_model"

    def run(self, data: VerificationTask, ctx: RunContext) -> Finding:
        finding = data.finding
        comparisons = compare_figures(data.claims, ctx.settings.numeric_tolerance)

        # 1. Deterministic: matching figures settle it without a model.
        settled = self.settle_numerically(finding, data.claims, comparisons)
        if settled is not None:
            ctx.step.increment("deterministic_rejections")
            return settled

        # 2. Model: full context, stronger model, skeptical prompt.
        model = self.model_for(ctx)
        ctx.step.set_model(model)
        try:
            result = ctx.provider.generate_structured(
                prompt=self.build_prompt(data, comparisons),
                schema=VerifierDecision,
                model=model,
            )
        except Exception as exc:  # noqa: BLE001
            # Unverified is shown as unverified, never silently passed as
            # confirmed and never silently dropped.
            logger.warning("verification failed for %s: %s", finding.finding_id, exc)
            return finding.model_copy(
                update={
                    "verifier_status": "NOT_CHECKED",
                    "verifier_reason": f"Verification unavailable ({type(exc).__name__}).",
                }
            )

        ctx.step.record_llm_call(
            prompt_tokens=result.usage.prompt_tokens,
            output_tokens=result.usage.output_tokens,
            retries=result.usage.retries,
            throttled_s=result.usage.throttled_s,
        )
        return self.apply(finding, result.data)

    # -- deterministic path --------------------------------------------------

    @staticmethod
    def settle_numerically(
        finding: Finding, claims: list[Claim], comparisons: list[NumericComparison]
    ) -> Finding | None:
        """Reject a candidate whose figures agree once units are normalized.

        Applies only when the clash is about figures: the judge typed it
        NUMERIC, or every cited claim carries a figure. Claims pointing in
        opposite directions are left to the model even if a number matches.
        """
        comparable = [c for c in comparisons if c.result != "INCOMPARABLE"]
        if not comparable or any(c.result == "DIFFER" for c in comparable):
            return None

        about_figures = finding.contradiction_type == "NUMERIC" or all(
            c.norm_value is not None for c in claims
        )
        if not about_figures or _opposed_stances(claims):
            return None

        shown = "; ".join(
            f'"{c.left.quote}" and "{c.right.quote}" are both {c.left.norm_value:g} {c.left.norm_unit}'
            for c in comparable
        )
        return finding.model_copy(
            update={
                "verifier_status": "REJECTED",
                "verifier_reason": (
                    "The sources state the same figure in different notation once "
                    f"units are normalized: {shown}."
                ),
                "original_confidence": finding.confidence,
                "confidence": 1.0,
            }
        )

    # -- model path ----------------------------------------------------------

    @staticmethod
    def build_prompt(task: VerificationTask, comparisons: list[NumericComparison]) -> str:
        finding = task.finding
        documents = {d.meta.doc_id: d for d in task.documents}

        blocks = []
        for claim in task.claims:
            document = documents.get(claim.doc_id)
            meta = document.meta if document else None
            context = (
                document.context_window(claim.paragraph_index, before=1, after=1)
                if document
                else claim.quote
            )
            lines = [
                f"### {claim.claim_id}",
                f"Source: {(meta.source_name or meta.title) if meta else claim.doc_id} "
                f"({claim.doc_id}), published {meta.published if meta and meta.published else 'date not stated'}",
                f'Quote: "{claim.quote}"',
                f"Claim: {claim.text}",
                f"Time frame: {claim.time_ref or 'not stated'}",
                f"Stated condition: {claim.conditions or 'none'}",
                "Context:",
                *(f"> {line}" if line else ">" for line in context.splitlines()),
            ]
            blocks.append("\n".join(lines))

        return render_prompt(
            "verifier.v1",
            subject=finding.subject,
            judge_type=finding.contradiction_type or "unspecified",
            judge_confidence=f"{finding.confidence:.2f}",
            judge_rationale=finding.rationale or "(none given)",
            claims="\n\n".join(blocks),
            facts=describe_facts(task, comparisons),
        )

    @staticmethod
    def apply(finding: Finding, decision: VerifierDecision) -> Finding:
        update: dict = {
            "verifier_status": decision.status,
            "verifier_reason": decision.reason.strip(),
            "original_confidence": finding.confidence,
            "confidence": clamp_confidence(decision.confidence),
        }
        if decision.contradiction_type != finding.contradiction_type:
            update["original_contradiction_type"] = finding.contradiction_type
            update["contradiction_type"] = decision.contradiction_type
        return finding.model_copy(update=update)


# --------------------------------------------------------------------------
# deterministic facts
# --------------------------------------------------------------------------


def compare_figures(claims: list[Claim], tolerance: float) -> list[NumericComparison]:
    """Compare normalized figures across every cross-document pair of claims."""
    out: list[NumericComparison] = []
    for left, right in combinations(claims, 2):
        if left.doc_id == right.doc_id:
            continue
        if left.norm_value is None or right.norm_value is None:
            continue
        if left.norm_unit != right.norm_unit:
            out.append(NumericComparison(left, right, "INCOMPARABLE", float("nan")))
            continue
        gap = relative_gap(left.norm_value, right.norm_value)
        out.append(
            NumericComparison(left, right, "AGREE" if gap <= tolerance else "DIFFER", gap)
        )
    return out


def describe_facts(task: VerificationTask, comparisons: list[NumericComparison]) -> str:
    """Render the deterministic facts the model should rely on."""
    lines: list[str] = []

    for c in comparisons:
        if c.result == "INCOMPARABLE":
            lines.append(
                f"- Figures: {c.left.claim_id} is in {c.left.norm_unit}, "
                f"{c.right.claim_id} is in {c.right.norm_unit}. These measure "
                "different kinds of quantity and cannot be compared directly."
            )
        else:
            verb = "MATCH" if c.result == "AGREE" else f"DIFFER by {c.gap:.1%}"
            lines.append(
                f"- Figures after unit normalization: {c.left.claim_id} = "
                f"{c.left.norm_value:g} {c.left.norm_unit}, {c.right.claim_id} = "
                f"{c.right.norm_value:g} {c.right.norm_unit}. They {verb}."
            )

    conditional = [c for c in task.claims if c.conditions]
    if conditional:
        for c in task.claims:
            lines.append(
                f"- Stated condition for {c.claim_id}: "
                f"{repr(c.conditions) if c.conditions else 'none'}"
            )

    dated = []
    for d in task.documents:
        if any(c.doc_id == d.meta.doc_id for c in task.claims):
            dated.append((d.meta.doc_id, d.meta.published, _parse_date(d.meta.published)))
    if len(dated) >= 2:
        for doc_id, raw, _ in dated:
            lines.append(f"- {doc_id} was published {raw or 'on an unstated date'}.")
        known = [(doc_id, when) for doc_id, _, when in dated if when]
        if len(known) >= 2:
            newest = max(known, key=lambda item: item[1])
            oldest = min(known, key=lambda item: item[1])
            days = (newest[1] - oldest[1]).days
            if days > 0:
                lines.append(
                    f"- {newest[0]} is the newer source, by {days} days."
                )

    return "\n".join(lines) if lines else "- No figures, conditions or dates to compare."


def _opposed_stances(claims: list[Claim]) -> bool:
    stances = {(c.stance or "").lower() for c in claims}
    return {"positive", "negative"} <= stances


_DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%B %d, %Y", "%d %b %Y", "%b %d, %Y", "%B %Y", "%Y")


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    text = raw.strip().rstrip(".")
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None

