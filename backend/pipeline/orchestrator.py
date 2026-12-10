"""The pipeline: documents in, ``AnalysisResult`` out.

An explicit orchestrator rather than a framework, so the things this project is
judged on stay in plain view: which agent runs when, what it receives, how
failures and retries are handled, and the trace that records all of it.

Stages run in order. Within the extraction stage, documents are processed
concurrently -- they are independent, and extraction dominates wall-clock time.
"""

from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

from backend.agents.aligner import AlignerAgent
from backend.agents.base import RunContext
from backend.agents.extractor import ExtractorAgent
from backend.config import Settings, get_settings
from backend.llm.provider import LLMProvider, get_provider
from backend.models.schemas import (
    AgentName,
    AnalysisResult,
    AnalysisStatus,
    Claim,
    IngestedDocument,
)
from backend.pipeline.trace import Tracer

logger = logging.getLogger("clashmap.pipeline")

#: Called after every stage with the partial result, e.g. to persist progress.
UpdateHook = Callable[[AnalysisResult], None]

STAGES: tuple[AgentName, ...] = (
    AgentName.INGEST,
    AgentName.EXTRACTOR,
    AgentName.ALIGNER,
)


class PipelineError(RuntimeError):
    """A stage failed and the run cannot produce a meaningful result."""


class Pipeline:
    """Runs the agent pipeline over a set of ingested documents."""

    def __init__(
        self,
        provider: LLMProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.provider = provider or get_provider(self.settings)
        self.extractor = ExtractorAgent()
        self.aligner = AlignerAgent()

    def run(
        self,
        documents: list[IngestedDocument],
        *,
        analysis_id: str | None = None,
        topic: str | None = None,
        stop_after: AgentName | None = None,
        tracer: Tracer | None = None,
        on_update: UpdateHook | None = None,
    ) -> AnalysisResult:
        """Run every stage up to and including ``stop_after``."""
        tracer = tracer or Tracer()
        result = AnalysisResult(
            analysis_id=analysis_id or uuid.uuid4().hex[:12],
            status=AnalysisStatus.RUNNING,
            topic=topic,
            documents=[d.meta for d in documents],
        )

        def publish() -> None:
            result.trace = tracer.snapshot()
            if on_update is not None:
                try:
                    on_update(result)
                except Exception:  # noqa: BLE001 - persistence must not kill a run
                    logger.exception("on_update hook failed")

        try:
            self._ingest(documents, tracer)
            publish()
            if stop_after is AgentName.INGEST:
                return self._finish(result, tracer, publish)

            result.claims = self._extract(documents, tracer)
            publish()
            if stop_after is AgentName.EXTRACTOR:
                return self._finish(result, tracer, publish)

            result.groups = self._align(result.claims, tracer)
            publish()
            return self._finish(result, tracer, publish)

        except Exception as exc:  # noqa: BLE001 - recorded on the result
            logger.exception("pipeline failed")
            result.status = AnalysisStatus.FAILED
            result.error = f"{type(exc).__name__}: {exc}"
            result.completed_at = datetime.now(timezone.utc)
            publish()
            return result

    # -- stages ------------------------------------------------------------

    def _ingest(self, documents: list[IngestedDocument], tracer: Tracer) -> None:
        with tracer.step(AgentName.INGEST, message="Parsing documents") as step:
            limit = self.settings.max_documents
            if not 2 <= len(documents) <= limit:
                raise PipelineError(
                    f"need between 2 and {limit} documents, got {len(documents)}"
                )
            step.set_inputs(len(documents))
            step.set_outputs(sum(len(d.paragraphs) for d in documents))
            step.note(
                f"{len(documents)} documents, "
                f"{sum(len(d.paragraphs) for d in documents)} paragraphs"
            )

    def _extract(
        self, documents: list[IngestedDocument], tracer: Tracer
    ) -> list[Claim]:
        with tracer.step(AgentName.EXTRACTOR, message="Extracting claims") as step:
            step.set_inputs(len(documents))
            ctx = RunContext(provider=self.provider, settings=self.settings, step=step)

            workers = max(1, min(self.settings.max_concurrency, len(documents)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                batches = list(pool.map(lambda d: self.extractor.run(d, ctx), documents))

            # Preserve document order regardless of completion order.
            claims = [claim for batch in batches for claim in batch]
            if not claims:
                raise PipelineError("no claims could be extracted from any document")
            step.set_outputs(len(claims))
            step.note(f"{len(claims)} claims extracted")
            return claims

    def _align(self, claims: list[Claim], tracer: Tracer):
        with tracer.step(AgentName.ALIGNER, message="Aligning claims") as step:
            step.set_inputs(len(claims))
            ctx = RunContext(provider=self.provider, settings=self.settings, step=step)
            groups = self.aligner.run(claims, ctx)
            multi = sum(1 for g in groups if len(g.claim_ids) > 1)
            step.note(f"{multi} cross-source groups, {len(groups) - multi} single-source")
            return groups

    # -- completion --------------------------------------------------------

    @staticmethod
    def _finish(
        result: AnalysisResult, tracer: Tracer, publish: Callable[[], None]
    ) -> AnalysisResult:
        result.status = AnalysisStatus.COMPLETE
        result.completed_at = datetime.now(timezone.utc)
        publish()
        return result
