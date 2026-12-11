"""Core domain schemas for ClashMap.

These are the contract between agents. Every agent takes and returns one of
these (or a thin LLM-facing wrapper from ``llm_io``), so agents stay
independently testable and swappable.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------
# Enums / literals
# --------------------------------------------------------------------------

FindingKind = Literal["CONSENSUS", "CONTRADICTION", "UNIQUE"]

ContradictionType = Literal["DIRECT", "NUMERIC", "TEMPORAL", "CONDITIONAL"]

VerifierStatus = Literal["CONFIRMED", "REJECTED", "DOWNGRADED", "NOT_CHECKED"]

JudgeVerdict = Literal["AGREE", "CONTRADICT", "UNIQUE"]


class AnalysisStatus(str, Enum):
    """Lifecycle of a single analysis run."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


class AgentName(str, Enum):
    """Stable identifiers used in the pipeline trace."""

    INGEST = "ingest"
    EXTRACTOR = "extractor"
    ALIGNER = "aligner"
    JUDGE = "judge"
    VERIFIER = "verifier"
    REPORTER = "reporter"


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------


class Paragraph(BaseModel):
    """One addressable unit of source text.

    ``char_start``/``char_end`` index into the document's full normalized text,
    which is what lets the UI highlight a quote in its surrounding context.
    """

    paragraph_index: int = Field(ge=0)
    text: str
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)


class DocumentMeta(BaseModel):
    """Everything about a source document except its body text."""

    doc_id: str
    title: str
    source_name: str | None = None
    published: str | None = Field(
        default=None,
        description="Publication date as stated in the document, free-form "
        "(e.g. '2026-03-14', 'March 2026'). Drives TEMPORAL reasoning.",
    )
    filename: str | None = None
    media_type: str | None = None
    char_count: int = 0
    paragraph_count: int = 0


class IngestedDocument(BaseModel):
    """A parsed document: metadata, full text, and addressable paragraphs."""

    meta: DocumentMeta
    text: str
    paragraphs: list[Paragraph] = Field(default_factory=list)

    def paragraph(self, index: int) -> Paragraph | None:
        for p in self.paragraphs:
            if p.paragraph_index == index:
                return p
        return None

    def context_window(self, index: int, before: int = 1, after: int = 1) -> str:
        """Paragraphs around ``index``, joined.

        The verifier reads this rather than the bare claim text -- seeing the
        surrounding argument is what lets it reject a false alarm.
        """
        lo, hi = max(0, index - before), index + after
        chunk = [p.text for p in self.paragraphs if lo <= p.paragraph_index <= hi]
        return "\n\n".join(chunk)


# --------------------------------------------------------------------------
# Claims
# --------------------------------------------------------------------------


class Claim(BaseModel):
    """One atomic, checkable statement made by one document.

    ``quote`` must appear verbatim in the source; ingest/extractor verify this
    and record the offsets so the UI can highlight it.
    """

    model_config = ConfigDict(populate_by_name=True)

    claim_id: str
    doc_id: str
    text: str = Field(description="Normalized, self-contained restatement.")
    quote: str = Field(description="Exact supporting quote from the source.")
    paragraph_index: int = Field(ge=0)
    char_start: int | None = None
    char_end: int | None = None

    subject: str = Field(description="Entity or topic the claim is about.")
    value: float | None = None
    unit: str | None = None
    time_ref: str | None = None
    conditions: str | None = None
    stance: str | None = None

    # Filled in by deterministic normalization (ingest/normalize.py), not by
    # the LLM -- this is what makes NUMERIC comparison trustworthy.
    norm_value: float | None = Field(
        default=None, description="Value converted to norm_unit's base unit."
    )
    norm_unit: str | None = Field(
        default=None, description="Canonical unit after normalization."
    )


# --------------------------------------------------------------------------
# Alignment
# --------------------------------------------------------------------------


class ClaimGroup(BaseModel):
    """Claims from different documents judged to be about the same subject."""

    group_id: str
    claim_ids: list[str]
    subject: str
    similarity: float | None = Field(
        default=None, description="Mean pairwise cosine similarity of members."
    )
    confirmed_by_llm: bool = False


# --------------------------------------------------------------------------
# Findings
# --------------------------------------------------------------------------


class EvidenceRef(BaseModel):
    """Pointer from a finding back to an exact span of a source document."""

    claim_id: str
    doc_id: str
    quote: str
    paragraph_index: int
    char_start: int | None = None
    char_end: int | None = None


class Finding(BaseModel):
    """A consensus point, contradiction, or unique insight."""

    finding_id: str
    kind: FindingKind
    contradiction_type: ContradictionType | None = None
    subject: str = ""
    claim_ids: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    rationale: str = ""

    verifier_status: VerifierStatus = "NOT_CHECKED"
    verifier_reason: str | None = None
    original_contradiction_type: ContradictionType | None = Field(
        default=None,
        description="Type the judge assigned, if the verifier downgraded it.",
    )
    original_confidence: float | None = None
    verifier_trail: list[str] = Field(
        default_factory=list,
        description=(
            "What the verifier did, step by step, when it took more than one look: "
            "its first reading, the context it asked for, and its final ruling."
        ),
    )

    @property
    def is_live(self) -> bool:
        """True if this finding belongs in the final report."""
        return self.verifier_status != "REJECTED"


class Takeaway(BaseModel):
    """One ranked, actionable conclusion, linked back to its evidence."""

    takeaway_id: str
    text: str
    rank: int = Field(ge=1)
    importance: float = Field(default=0.0, ge=0.0, le=1.0)
    finding_ids: list[str] = Field(default_factory=list)


MatrixVerdict = Literal["contradiction", "explained", "consensus", "unique", "rejected"]


class MatrixRow(BaseModel):
    """One subject across every source: who says what, and how it was ruled.

    ``cells`` maps doc_id -> the claim ids that source contributes; a source
    with nothing to say on the subject is simply absent.
    """

    row_id: str
    finding_id: str
    subject: str
    verdict: MatrixVerdict
    contradiction_type: ContradictionType | None = None
    verifier_status: VerifierStatus = "NOT_CHECKED"
    cells: dict[str, list[str]] = Field(default_factory=dict)


# --------------------------------------------------------------------------
# Trace
# --------------------------------------------------------------------------


class TraceStep(BaseModel):
    """One pipeline step, as shown in the live UI.

    This is the agentic behaviour made visible: counts in, counts out, retries,
    self-corrections, and how long each agent took.
    """

    step_index: int
    agent: AgentName
    status: Literal["RUNNING", "OK", "FAILED"] = "RUNNING"
    started_at: datetime = Field(default_factory=_utcnow)
    finished_at: datetime | None = None
    duration_ms: int | None = None

    inputs_count: int = 0
    outputs_count: int = 0
    model: str | None = None
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    llm_calls: int = 0
    retries: int = Field(
        default=0, description="Schema-validation retries (self-correction)."
    )
    message: str = ""
    detail: dict[str, int | str | float] = Field(default_factory=dict)
    error: str | None = None


# --------------------------------------------------------------------------
# Result
# --------------------------------------------------------------------------


class AnalysisResult(BaseModel):
    """The complete output of one pipeline run."""

    analysis_id: str
    status: AnalysisStatus = AnalysisStatus.PENDING
    topic: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)
    completed_at: datetime | None = None

    documents: list[DocumentMeta] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    groups: list[ClaimGroup] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)

    executive_summary: str = ""
    takeaways: list[Takeaway] = Field(default_factory=list)
    matrix: list[MatrixRow] = Field(default_factory=list)
    trace: list[TraceStep] = Field(default_factory=list)
    error: str | None = None
    #: Degradations a reader must know about: a document that could not be
    #: read, subjects the judge could not rule on, unverified findings.
    warnings: list[str] = Field(default_factory=list)
    #: "replay" when this result re-plays a recorded run (demo insurance);
    #: the UI must say so. ``replay_of`` is the recorded analysis id.
    mode: Literal["live", "replay"] = "live"
    replay_of: str | None = None

    # -- convenience views used by the API and the UI ----------------------

    def live_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.is_live]

    def contradictions(self) -> list[Finding]:
        return [
            f
            for f in self.live_findings()
            if f.kind == "CONTRADICTION"
        ]

    def rejected(self) -> list[Finding]:
        return [f for f in self.findings if f.verifier_status == "REJECTED"]

    def claim_by_id(self, claim_id: str) -> Claim | None:
        for c in self.claims:
            if c.claim_id == claim_id:
                return c
        return None
