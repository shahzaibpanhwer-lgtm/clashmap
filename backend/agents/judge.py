"""Judge agent: decide AGREE / CONTRADICT / UNIQUE for one aligned group.

The judge works semantically, from quotes, conditions, time references and
publication dates. It deliberately does NOT receive the unit-normalized figures:
those are the verifier's deterministic tool, which is part of what lets the
verifier overrule the judge rather than merely repeat it.
"""

from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from backend.agents.base import Agent, RunContext, render_prompt
from backend.agents.evidence import clamp_confidence, evidence_for
from backend.models.schemas import (
    Claim,
    ClaimGroup,
    ContradictionType,
    DocumentMeta,
    Finding,
)

logger = logging.getLogger("clashmap.judge")


class JudgeTask(BaseModel):
    """One aligned group plus what the judge needs to read it."""

    group: ClaimGroup
    claims: list[Claim]
    documents: list[DocumentMeta]


class JudgedRelation(BaseModel):
    """One relation the model found among the group's claims."""

    verdict: Literal["AGREE", "CONTRADICT"]
    claim_ids: list[str] = Field(description="Claims in this relation.")
    contradiction_type: ContradictionType | None = Field(
        default=None, description="Required for CONTRADICT, null for AGREE."
    )
    confidence: float = Field(description="0 to 1.")
    rationale: str = Field(description="One or two sentences for an analyst.")

    @model_validator(mode="after")
    def _type_matches_verdict(self) -> "JudgedRelation":
        if self.verdict == "CONTRADICT" and self.contradiction_type is None:
            raise ValueError(
                "contradiction_type is required when verdict is CONTRADICT: "
                "choose DIRECT, NUMERIC, TEMPORAL or CONDITIONAL"
            )
        if self.verdict == "AGREE":
            self.contradiction_type = None
        return self


class JudgeOutput(BaseModel):
    relations: list[JudgedRelation]


class JudgeAgent(Agent[JudgeTask, list[Finding]]):
    """Turns one aligned group into consensus, contradiction or unique findings."""

    name = "judge"
    model_setting = "judge_model"

    def run(self, data: JudgeTask, ctx: RunContext) -> list[Finding]:
        documents = {c.doc_id for c in data.claims}

        # A subject only one source addresses is a unique insight by
        # definition. That is a decision, not a judgement call: no model needed.
        if len(documents) < 2:
            return [self.unique_finding(c, data) for c in data.claims]

        model = self.model_for(ctx)
        ctx.step.set_model(model)
        result = ctx.provider.generate_structured(
            prompt=self.build_prompt(data), schema=JudgeOutput, model=model
        )
        ctx.step.record_usage(result.usage)
        return self.to_findings(result.data, data)

    # -- prompt ------------------------------------------------------------

    @staticmethod
    def build_prompt(task: JudgeTask) -> str:
        used = {c.doc_id for c in task.claims}
        sources = "\n".join(
            f"- {d.doc_id}: {d.source_name or d.title}, published {d.published or 'date not stated'}"
            for d in task.documents
            if d.doc_id in used
        )
        claims = "\n\n".join(
            "\n".join(
                line
                for line in (
                    f"- id: {c.claim_id}",
                    f"  document: {c.doc_id}",
                    f"  claim: {c.text}",
                    f'  quote: "{c.quote}"',
                    f"  time frame: {c.time_ref}" if c.time_ref else None,
                    f"  stated condition: {c.conditions}" if c.conditions else None,
                )
                if line
            )
            for c in task.claims
        )
        return render_prompt(
            "judge.v1", subject=task.group.subject, sources=sources, claims=claims
        )

    # -- conversion --------------------------------------------------------

    def to_findings(self, output: JudgeOutput, task: JudgeTask) -> list[Finding]:
        by_id = {c.claim_id: c for c in task.claims}
        findings: list[Finding] = []

        for n, relation in enumerate(output.relations, 1):
            # Ignore ids the model invented; keep the ones that exist.
            members = [by_id[i] for i in dict.fromkeys(relation.claim_ids) if i in by_id]
            if len({c.doc_id for c in members}) < 2:
                logger.info(
                    "%s: dropping relation citing fewer than two documents",
                    task.group.group_id,
                )
                continue

            findings.append(
                Finding(
                    finding_id=f"{task.group.group_id}_f{n}",
                    kind="CONTRADICTION" if relation.verdict == "CONTRADICT" else "CONSENSUS",
                    contradiction_type=relation.contradiction_type,
                    subject=task.group.subject,
                    claim_ids=[c.claim_id for c in members],
                    evidence=evidence_for(members),
                    confidence=clamp_confidence(relation.confidence),
                    rationale=relation.rationale.strip(),
                )
            )
        return self.merge_same_clash(findings, by_id)

    #: Types that assert a real disagreement, and so may be merged together.
    HARD_TYPES = frozenset({"DIRECT", "NUMERIC"})

    def merge_same_clash(
        self, findings: list[Finding], by_id: dict[str, Claim]
    ) -> list[Finding]:
        """One subject, same sources, hard clash -> one finding, not two cards.

        The judge sometimes reports a single disagreement twice from two
        angles: "should strengthen" vs "will weaken" (DIRECT) and "+high single
        digits" vs "-mid single digits" (NUMERIC). To a reader that is one
        clash with more evidence. The higher-confidence type leads; ties keep
        the judge's own order.

        TEMPORAL / CONDITIONAL candidates are never folded into a hard clash:
        if the verifier then downgraded the merged finding, a real
        contradiction would vanish with it.
        """
        merged: list[Finding] = []
        index: dict[frozenset[str], int] = {}
        for finding in findings:
            hard = (
                finding.kind == "CONTRADICTION"
                and finding.contradiction_type in self.HARD_TYPES
            )
            docs = frozenset(by_id[i].doc_id for i in finding.claim_ids)
            if not hard or docs not in index:
                if hard:
                    index[docs] = len(merged)
                merged.append(finding)
                continue

            lead = merged[index[docs]]
            if finding.confidence > lead.confidence:
                lead, other = finding.model_copy(update={"finding_id": lead.finding_id}), lead
            else:
                other = finding
            claim_ids = list(dict.fromkeys(lead.claim_ids + other.claim_ids))
            merged[index[docs]] = lead.model_copy(
                update={
                    "claim_ids": claim_ids,
                    "evidence": evidence_for([by_id[i] for i in claim_ids]),
                    "rationale": f"{lead.rationale} Also: {other.rationale}",
                }
            )
        return merged

    @staticmethod
    def unique_finding(claim: Claim, task: JudgeTask) -> Finding:
        source = next(
            (d.source_name or d.title for d in task.documents if d.doc_id == claim.doc_id),
            claim.doc_id,
        )
        return Finding(
            finding_id=f"{task.group.group_id}_u_{claim.claim_id}",
            kind="UNIQUE",
            subject=claim.subject,
            claim_ids=[claim.claim_id],
            evidence=evidence_for([claim]),
            confidence=1.0,
            rationale=f"Only {source} addresses this; no other source makes a comparable claim.",
        )
