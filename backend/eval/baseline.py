"""The single-prompt baseline: what you get by pasting the documents into a chatbot.

One call, every document in full, a careful prompt with the same type
definitions the judge uses, and the same model. Its answer is turned into an
``AnalysisResult`` so ``metrics.evaluate`` scores it exactly as it scores
ClashMap. Every quote it gives is also checked against the sources with the
strict checker in ``backend.audit.quotes``.

There is no verifier, so every finding stays NOT_CHECKED: "before" and "after
verifier" are the same number for the baseline.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from backend.agents.base import render_prompt
from backend.audit.quotes import AuditSummary, check_quote
from backend.llm.provider import LLMProvider, Usage
from backend.models.schemas import (
    AnalysisResult,
    AnalysisStatus,
    Claim,
    ContradictionType,
    EvidenceRef,
    Finding,
    IngestedDocument,
)

PROMPT = "baseline.v1"


class BaselineEvidence(BaseModel):
    doc_id: str
    statement: str = Field(description="One sentence: what this source states.")
    quote: str = Field(description="Exact words copied from this document.")


class BaselineFinding(BaseModel):
    kind: Literal["CONTRADICTION", "CONSENSUS", "UNIQUE"]
    contradiction_type: ContradictionType | None = None
    subject: str
    explanation: str
    evidence: list[BaselineEvidence]


class BaselineOutput(BaseModel):
    findings: list[BaselineFinding]


@dataclass
class BaselineRun:
    result: AnalysisResult
    audit: AuditSummary
    usage: Usage
    seconds: float
    raw: BaselineOutput
    #: The same result keeping only findings whose every quote is in the
    #: document it is attributed to.
    grounded: AnalysisResult = field(init=False)

    def __post_init__(self) -> None:
        self.grounded = grounded_only(self.result, self.audit)


def build_prompt(documents: list[IngestedDocument]) -> str:
    sources = "\n".join(
        f"- {d.meta.doc_id}: {d.meta.source_name or d.meta.title}, "
        f"published {d.meta.published or 'date not stated'}"
        for d in documents
    )
    bodies = "\n\n".join(
        f'<document id="{d.meta.doc_id}">\n{d.text}\n</document>' for d in documents
    )
    return render_prompt(PROMPT, count=len(documents), sources=sources, documents=bodies)


def to_result(
    output: BaselineOutput, documents: list[IngestedDocument], topic: str | None
) -> tuple[AnalysisResult, AuditSummary]:
    """Shape the baseline's answer like a pipeline result, checking each quote."""
    known = {d.meta.doc_id for d in documents}
    claims: list[Claim] = []
    findings: list[Finding] = []
    audit = AuditSummary()

    for n, item in enumerate(output.findings, 1):
        ids: list[str] = []
        refs: list[EvidenceRef] = []
        for ev in item.evidence:
            if ev.doc_id not in known:
                continue
            check = check_quote(ev.quote, documents, ev.doc_id)
            audit.checks.append(check)
            claim = Claim(
                claim_id=f"b{n}_{len(claims) + 1}",
                doc_id=ev.doc_id,
                text=ev.statement,
                quote=ev.quote,
                paragraph_index=check.paragraph_index or 0,
                subject=item.subject,
            )
            claims.append(claim)
            ids.append(claim.claim_id)
            refs.append(EvidenceRef(
                claim_id=claim.claim_id, doc_id=ev.doc_id,
                quote=ev.quote, paragraph_index=claim.paragraph_index,
            ))
        findings.append(Finding(
            finding_id=f"b{n}",
            kind=item.kind,
            contradiction_type=item.contradiction_type if item.kind == "CONTRADICTION" else None,
            subject=item.subject,
            claim_ids=ids,
            evidence=refs,
            rationale=item.explanation,
        ))

    result = AnalysisResult(
        analysis_id=f"baseline-{uuid.uuid4().hex[:8]}",
        status=AnalysisStatus.COMPLETE,
        topic=topic,
        documents=[d.meta for d in documents],
        claims=claims,
        findings=findings,
    )
    return result, audit


def grounded_only(result: AnalysisResult, audit: AuditSummary) -> AnalysisResult:
    """Drop findings that rest on any quote not found in its own document."""
    bad = {
        c.claim_id
        for c, check in zip(result.claims, audit.checks)
        if check.status != "exact"
    }
    findings = [f for f in result.findings if f.claim_ids and not bad & set(f.claim_ids)]
    return result.model_copy(update={"findings": findings})


def run_baseline(
    documents: list[IngestedDocument],
    provider: LLMProvider,
    model: str,
    topic: str | None = None,
) -> BaselineRun:
    started = time.monotonic()
    answer = provider.generate_structured(
        prompt=build_prompt(documents), schema=BaselineOutput, model=model
    )
    seconds = time.monotonic() - started
    result, audit = to_result(answer.data, documents, topic)
    return BaselineRun(result=result, audit=audit, usage=answer.usage, seconds=seconds, raw=answer.data)


def audit_claims(result: AnalysisResult, documents: list[IngestedDocument]) -> AuditSummary:
    """The same strict check, applied to a ClashMap result's claims."""
    return AuditSummary([check_quote(c.quote, documents, c.doc_id) for c in result.claims])
