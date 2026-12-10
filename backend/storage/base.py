"""Where analyses live: one interface, a local implementation, Firestore later.

The API only talks to ``AnalysisStore``. Everything a run produces is stored:
the result (updated after every stage, so the UI can watch it progress), the
parsed documents (the evidence view needs their paragraphs), and the raw
uploads (provenance).
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from datetime import datetime

from pydantic import BaseModel, Field

from backend.models.schemas import AnalysisResult, AnalysisStatus, IngestedDocument

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class InvalidId(ValueError):
    """An id that could escape the storage root or is otherwise malformed."""


def check_id(value: str, what: str = "id") -> str:
    if not _ID.match(value or ""):
        raise InvalidId(f"invalid {what}: {value!r}")
    return value


class AnalysisSummary(BaseModel):
    """What a list of analyses shows, without loading every result."""

    analysis_id: str
    status: AnalysisStatus
    topic: str | None = None
    mode: str = "live"
    created_at: datetime
    completed_at: datetime | None = None
    sources: list[str] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)

    @classmethod
    def of(cls, result: AnalysisResult) -> "AnalysisSummary":
        counts = {"contradictions": 0, "explained": 0, "rejected": 0,
                  "consensus": 0, "unique": 0}
        for f in result.findings:
            if f.kind == "CONSENSUS":
                counts["consensus"] += 1
            elif f.kind == "UNIQUE":
                counts["unique"] += 1
            elif f.verifier_status == "REJECTED":
                counts["rejected"] += 1
            elif f.verifier_status == "DOWNGRADED":
                counts["explained"] += 1
            else:
                counts["contradictions"] += 1
        return cls(
            analysis_id=result.analysis_id,
            status=result.status,
            topic=result.topic,
            mode=result.mode,
            created_at=result.created_at,
            completed_at=result.completed_at,
            sources=[d.source_name or d.title for d in result.documents],
            counts=counts,
        )


class AnalysisStore(ABC):
    """Persistence for analyses. Implementations must be thread-safe."""

    name: str = "store"

    @abstractmethod
    def save_result(self, result: AnalysisResult) -> None: ...

    @abstractmethod
    def get_result(self, analysis_id: str) -> AnalysisResult | None: ...

    @abstractmethod
    def list_results(self, limit: int = 50) -> list[AnalysisSummary]: ...

    @abstractmethod
    def save_documents(self, analysis_id: str, documents: list[IngestedDocument]) -> None: ...

    @abstractmethod
    def get_documents(self, analysis_id: str) -> list[IngestedDocument] | None: ...

    @abstractmethod
    def save_upload(self, analysis_id: str, filename: str, data: bytes) -> None: ...
