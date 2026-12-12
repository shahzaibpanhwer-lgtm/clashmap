"""Verifier agent: independently re-check every candidate contradiction.

This is the project's main differentiator, and it is built so that agreeing
with the judge is not automatic. The verifier differs from the judge on four
axes at once:

* **Deterministic tools.** Figures are compared in Python after unit
  normalization. When they match, the finding is rejected without asking a
  model at all -- "1,180 tonnes" vs "1.18kt" never reaches an LLM.
* **More context.** It reads the paragraphs around each quote, where the
  conditions, caveats and "this replaces our earlier view" usually live.
* **A second look it asks for itself.** When its confidence is low, or it
  says the context shown cannot settle a check, it re-reads each source with
  a wider window and rules again. Its steps are kept on the finding, so an
  analyst sees what it was unsure about and whether the extra reading
  changed its mind.
* **A stronger model.**
* **A skeptical prompt,** ordered so that the explanations for an apparent
  clash (different subject, same figure, conditions, an update) are checked
  before a contradiction can be confirmed.
"""

from __future__ import annotations

import logging
import re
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


class VerifierChecks(BaseModel):
    """What the verifier model answers: one field per check, in order.

    The model does not pick the status. It answers each question, and
    ``decide`` applies them in a fixed order. That makes the procedure
    auditable and stops a model from jumping from "the figures differ"
    straight to "confirmed" without considering dates or conditions -- which
    the fast model did when asked for a status directly.
    """

    same_subject: bool = Field(
        description="True if the claims concern the same quantity, entity or question."
    )
    figures_equivalent: bool = Field(
        description="True if the figures match once units are normalized; false if none."
    )
    different_conditions: bool = Field(
        description="True if each claim rests on a different stated condition or scenario."
    )
    newer_source_cites_development: bool = Field(
        description=(
            "True if the newer source names a specific event, decision or data "
            "release as the basis for its view (e.g. 'following the March cut')."
        )
    )
    older_source_predates_development: bool = Field(
        description=(
            "True if the older source was published before that development, so "
            "it could not have taken it into account."
        )
    )
    different_periods: bool = Field(
        description="True if the claims are about different time periods."
    )
    both_can_be_true: bool = Field(
        description="True if both claims could hold at the same time."
    )
    clash_type: Literal["DIRECT", "NUMERIC"] = Field(
        description="If a real clash: DIRECT (opposite/exclusive) or NUMERIC (figures)."
    )
    confidence: float = Field(description="0 to 1, confidence in these answers.")
    reason: str = Field(description="One or two sentences for an analyst.")
    needs_more_context: bool = Field(
        default=False,
        description=(
            "True if the context shown leaves a check open and reading more of "
            "each source around the quotes would settle it."
        ),
    )
    context_needed: str = Field(
        default="",
        description="If more context is needed: what, in one short sentence.",
    )

    def decide(
        self, judge_type: str | None, revision_cue: bool = False
    ) -> tuple[VerifierDecision, str]:
        """Apply the checks in order; return the decision and the deciding rule.

        ``revision_cue`` is the deterministic finding that the newer claim's
        own paragraph uses update language. The staleness rule needs both it
        and the model's two timing answers: on its own the model once tied a
        development mentioned in a *neighbouring* paragraph to the wrong claim
        and downgraded a real contradiction.
        """
        kept = judge_type if judge_type in TRUE_CONTRADICTIONS + EXPLAINED_DIFFERENCES else self.clash_type

        def ruling(status: str, ctype: str, rule: str) -> tuple[VerifierDecision, str]:
            return (
                VerifierDecision(
                    status=status, contradiction_type=ctype,
                    confidence=self.confidence, reason=self.reason,
                ),
                rule,
            )

        if not self.same_subject:
            return ruling("REJECTED", kept, "different_subject")
        if self.figures_equivalent:
            return ruling("REJECTED", kept, "figures_equivalent")
        if self.different_conditions:
            return ruling("DOWNGRADED", "CONDITIONAL", "different_conditions")
        if (
            revision_cue
            and self.newer_source_cites_development
            and self.older_source_predates_development
        ):
            # Two factual questions, combined here rather than asking the model
            # "is this an update?" -- asked that way, the fast model decided a
            # source revising its OWN earlier forecast did not count.
            return ruling("DOWNGRADED", "TEMPORAL", "older_view_predates_development")
        if self.different_periods:
            return ruling("DOWNGRADED", "TEMPORAL", "different_periods")
        if self.both_can_be_true:
            return ruling("REJECTED", kept, "both_can_be_true")
        # Confirming does not re-type: "cut twice" vs "no cuts" is DIRECT or
        # NUMERIC depending on taste, and flipping it adds noise, not signal.
        confirmed = judge_type if judge_type in TRUE_CONTRADICTIONS else self.clash_type
        return ruling("CONFIRMED", confirmed, "genuine_clash")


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
        cue = bool(revision_cues(data))
        try:
            first = self.ask(data, comparisons, ctx, model, window=1)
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
        decision, rule = first.decide(finding.contradiction_type, revision_cue=cue)

        # 3. The verifier's own call: is one reading enough?
        wide = ctx.settings.verifier_wide_context
        trail: list[str] = []
        unsure = first.needs_more_context or first.confidence < ctx.settings.verifier_recheck_below
        if unsure and _wider_context_exists(data, wide):
            ctx.step.increment("context_requests")
            why = first.context_needed.strip() or (
                f"its confidence ({first.confidence:.2f}) was below "
                f"{ctx.settings.verifier_recheck_below:.2f}"
            )
            trail.append(
                f"First look: leaning {_STATUS_WORD[decision.status]} "
                f"({RULE_TEXT[rule]}), confidence {first.confidence:.2f}. "
                f"Asked to read {wide} paragraphs either side of each quote: "
                f"{_sentence(why)}"
            )
            try:
                second = self.ask(
                    data, comparisons, ctx, model, window=wide, first=first, why=why
                )
            except Exception as exc:  # noqa: BLE001 - the first ruling still stands
                logger.warning("second look failed for %s: %s", finding.finding_id, exc)
                trail.append(
                    f"The second look failed ({type(exc).__name__}), so the first "
                    "ruling stands."
                )
            else:
                again, again_rule = second.decide(finding.contradiction_type, revision_cue=cue)
                changed = again.status != decision.status
                if changed:
                    ctx.step.increment("rulings_changed")
                trail.append(
                    f"Second look: {_STATUS_WORD[again.status]} "
                    f"({RULE_TEXT[again_rule]}), confidence {second.confidence:.2f}"
                    + (
                        f". The wider reading changed the ruling from "
                        f"{_STATUS_WORD[decision.status]}."
                        if changed
                        else ". The wider reading confirmed the first ruling."
                    )
                )
                decision, rule = again, again_rule

        ctx.step.increment(f"rule_{rule}")
        return self.apply(finding, decision, trail)

    def ask(
        self,
        data: VerificationTask,
        comparisons: list[NumericComparison],
        ctx: RunContext,
        model: str,
        *,
        window: int,
        first: VerifierChecks | None = None,
        why: str = "",
    ) -> VerifierChecks:
        """One reading of the sources; usage is recorded on the step."""
        result = ctx.provider.generate_structured(
            prompt=self.build_prompt(data, comparisons, window=window, first=first, why=why),
            schema=VerifierChecks,
            model=model,
        )
        ctx.step.record_usage(result.usage)
        return result.data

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
    def build_prompt(
        task: VerificationTask,
        comparisons: list[NumericComparison],
        *,
        window: int = 1,
        first: VerifierChecks | None = None,
        why: str = "",
    ) -> str:
        finding = task.finding
        documents = {d.meta.doc_id: d for d in task.documents}

        blocks = []
        for claim in task.claims:
            document = documents.get(claim.doc_id)
            meta = document.meta if document else None
            context = (
                document.context_window(claim.paragraph_index, before=window, after=window)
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

        second_look = ""
        if first is not None:
            second_look = (
                "## Second look\n\n"
                "You have read these claims once. You were unsure: "
                f"{_sentence(why)} Below, each quote now comes with {window} "
                "paragraphs either side. Answer every check again from this wider "
                "reading. This is your final look, so set `needs_more_context` to "
                "false.\n\n"
                f"Your first answers, for reference: {first.model_dump_json(exclude={'needs_more_context', 'context_needed'})}\n\n"
            )
        return render_prompt(
            "verifier.v3",
            second_look=second_look,
            subject=finding.subject,
            judge_type=finding.contradiction_type or "unspecified",
            judge_confidence=f"{finding.confidence:.2f}",
            judge_rationale=finding.rationale or "(none given)",
            claims="\n\n".join(blocks),
            facts=describe_facts(task, comparisons),
        )

    @staticmethod
    def apply(
        finding: Finding, decision: VerifierDecision, trail: list[str] | None = None
    ) -> Finding:
        update: dict = {
            "verifier_status": decision.status,
            "verifier_reason": decision.reason.strip(),
            "original_confidence": finding.confidence,
            "confidence": clamp_confidence(decision.confidence),
            "verifier_trail": list(trail or []),
        }
        if decision.contradiction_type != finding.contradiction_type:
            update["original_contradiction_type"] = finding.contradiction_type
            update["contradiction_type"] = decision.contradiction_type
        return finding.model_copy(update=update)


#: The rule that decided a ruling, in words an analyst reads in the trail.
RULE_TEXT = {
    "different_subject": "the claims are about different things",
    "figures_equivalent": "the figures match once units are normalized",
    "different_conditions": "each rests on a different condition",
    "older_view_predates_development": "the older view predates the development the newer one cites",
    "different_periods": "they cover different periods",
    "both_can_be_true": "both can be true at once",
    "genuine_clash": "a genuine clash",
}
_STATUS_WORD = {"CONFIRMED": "confirmed", "REJECTED": "rejected", "DOWNGRADED": "explained"}


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else f"{text}."


def _wider_context_exists(task: VerificationTask, wide: int) -> bool:
    """True if a wider window shows any paragraph the first reading did not."""
    documents = {d.meta.doc_id: d for d in task.documents}
    for claim in task.claims:
        document = documents.get(claim.doc_id)
        if document is None:
            continue
        near = document.context_window(claim.paragraph_index, before=1, after=1)
        far = document.context_window(claim.paragraph_index, before=wide, after=wide)
        if far != near:
            return True
    return False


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

    lines.extend(revision_cues(task))

    return "\n".join(lines) if lines else "- No figures, conditions or dates to compare."


#: Language a source uses when it is updating a view in response to news. A
#: plain-text tool for the verifier, like the unit normalizer: the model is
#: told it is there, it does not have to notice it.
_REVISION_CUE = re.compile(
    r"\b(following|in light of|in the wake of|after the|since the"
    r"|now (?:see|expect|forecast|project|estimate)s?"
    r"|revis(?:e|ed|es|ing|ion)|updat(?:e|ed|es|ing)"
    # "replaces our January projection", not "customers replacing imported chips"
    # or "utilities replace old cable": only a view, forecast or figure is replaced.
    r"|replac(?:e|es|ed|ing)\s+(?:\w+\s+){0,3}?"
    r"(?:forecast|projection|estimate|view|figure|expectation|assumption|outlook)s?"
    r"|supersed\w*|no longer|previously"
    r"|earlier (?:forecast|projection|view|estimate)s?)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
#: Cues that point at an event ("after the March cut"). The event only makes an
#: older view stale if it could have happened after that view was published.
_EVENT_CUE = re.compile(r"following|in light of|in the wake of|after the|since the", re.IGNORECASE)
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")


def _names_a_fresh_development(sentence: str, earliest_older: date) -> bool:
    """True if the sentence carries a revision cue that could postdate the older source.

    "Car makers are cautious after the shortages of 2021 and 2022" uses an
    update word, but the event it names is years older than every source being
    compared, so it cannot be why a newer source differs from them. A cue whose
    own clause names only years before the earliest older source is ignored;
    every other cue counts, as before.
    """
    for match in _REVISION_CUE.finditer(sentence):
        if not _EVENT_CUE.fullmatch(match.group()):
            return True
        clause = re.split(r"[,;.]", sentence[match.end():], maxsplit=1)[0]
        years = [int(y) for y in _YEAR.findall(clause)]
        if not years or max(years) >= earliest_older.year:
            return True
    return False


def revision_cues(task: VerificationTask) -> list[str]:
    """Report revision language in the NEWER source's own paragraph.

    Only the newest dated source is checked: a revision cue matters when the
    view it updates is older than the sources it is being compared with.
    """
    dated = {
        d.meta.doc_id: (d, _parse_date(d.meta.published))
        for d in task.documents
        if any(c.doc_id == d.meta.doc_id for c in task.claims)
    }
    known = {doc_id: when for doc_id, (_, when) in dated.items() if when}
    if len(known) < 2:
        return []
    newest = max(known, key=known.get)
    older = [doc_id for doc_id, when in known.items() if when < known[newest]]
    if not older:
        return []

    document = dated[newest][0]
    earliest_older = min(known[doc_id] for doc_id in older)
    found: list[str] = []
    for claim in task.claims:
        if claim.doc_id != newest:
            continue
        paragraph = document.paragraph(claim.paragraph_index)
        text = paragraph.text if paragraph else claim.quote
        for sentence in _SENTENCE.split(text):
            if _names_a_fresh_development(sentence, earliest_older) and sentence not in found:
                found.append(sentence.strip())
    if not found:
        return []

    earlier = ", ".join(
        f"{doc_id} ({dated[doc_id][0].meta.published})" for doc_id in sorted(older)
    )
    quoted = " ".join(f'"{s}"' for s in found[:3])
    return [
        f"- Revision cue: {newest}, the newer source ({document.meta.published}), "
        f"frames its view as an update: {quoted} Published earlier: {earlier}."
    ]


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

