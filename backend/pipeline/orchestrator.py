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
from typing import Callable, TypeVar

from backend.agents.aligner import AlignerAgent
from backend.agents.base import RunContext
from backend.llm.retry import describe_failure, is_daily_quota
from backend.agents.evidence import HARD_TYPES, merge_findings, periods, periods_compatible
from backend.agents.extractor import ExtractorAgent
from backend.agents.judge import JudgeAgent, JudgeTask
from backend.agents.reporter import ReporterAgent
from backend.agents.verifier import VerificationTask, VerifierAgent
from backend.config import Settings, get_settings
from backend.llm.provider import LLMProvider, get_provider
from backend.models.schemas import (
    AgentName,
    AnalysisResult,
    AnalysisStatus,
    Claim,
    Finding,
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
    AgentName.JUDGE,
    AgentName.VERIFIER,
    AgentName.REPORTER,
)

T = TypeVar("T")
R = TypeVar("R")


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
        self.judge = JudgeAgent()
        self.verifier = VerifierAgent()
        self.reporter = ReporterAgent()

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

        if tracer.on_change is None:
            tracer.on_change = publish  # also publish when a stage *starts*

        try:
            self._ingest(documents, tracer)
            publish()
            if stop_after is AgentName.INGEST:
                return self._finish(result, tracer, publish)

            result.claims = self._extract(documents, tracer, result)
            publish()
            if stop_after is AgentName.EXTRACTOR:
                return self._finish(result, tracer, publish)

            result.groups = self._align(result.claims, tracer)
            publish()
            if stop_after is AgentName.ALIGNER:
                return self._finish(result, tracer, publish)

            result.findings = self._judge(result, tracer)
            publish()
            if stop_after is AgentName.JUDGE:
                return self._finish(result, tracer, publish)

            result.findings = self._verify(result, documents, tracer)
            publish()
            if stop_after is AgentName.VERIFIER:
                return self._finish(result, tracer, publish)

            self._report(result, tracer)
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
        self,
        documents: list[IngestedDocument],
        tracer: Tracer,
        result: AnalysisResult,
    ) -> list[Claim]:
        """Extract per document; one unreadable document does not sink the run.

        A comparison needs two sources, so the run continues as long as at
        least two documents produced claims, and says loudly which did not.
        """
        with tracer.step(AgentName.EXTRACTOR, message="Extracting claims") as step:
            step.set_inputs(len(documents))
            ctx = RunContext(provider=self.provider, settings=self.settings, step=step)

            quota_spent: set[str] = set()
            causes: dict[str, str] = {}

            def extract_one(doc: IngestedDocument) -> list[Claim] | None:
                try:
                    return self.extractor.run(doc, ctx)
                except Exception as exc:  # noqa: BLE001 - reported below
                    logger.warning("extraction failed for %s: %s", doc.meta.doc_id, exc)
                    causes[doc.meta.doc_id] = describe_failure(exc)
                    if is_daily_quota(exc):
                        quota_spent.add(doc.meta.doc_id)
                    return None

            batches = self._map(extract_one, documents)

            failed = [d for d, b in zip(documents, batches) if b is None]
            usable = [d for d, b in zip(documents, batches) if b]
            for doc in failed:
                step.increment("documents_failed")
                why = causes.get(doc.meta.doc_id, "the model was unavailable")
                result.warnings.append(
                    f"{_label(doc)} could not be analysed ({why}); "
                    "it is missing from every comparison."
                )
            if len(usable) < 2:
                hint = (
                    " The Gemini free daily quota for "
                    f"{self.settings.extractor_model} is used up; it resets at midnight "
                    "US Pacific time. Add a fallback model to MODEL_FALLBACKS in .env "
                    "(e.g. gemini-3.5-flash-lite>gemini-3.1-flash-lite) or run a replay."
                    if quota_spent
                    else f" Cause: {next(iter(causes.values()))}." if causes else ""
                )
                raise PipelineError(
                    f"only {len(usable)} of {len(documents)} documents yielded "
                    "claims; at least two are needed to compare sources." + hint
                )

            # Preserve document order regardless of completion order.
            claims = [claim for batch in batches if batch for claim in batch]
            step.set_outputs(len(claims))
            step.note(
                f"{len(claims)} claims extracted"
                + (f"; {len(failed)} document(s) failed" if failed else "")
            )
            return claims

    def _align(self, claims: list[Claim], tracer: Tracer):
        with tracer.step(AgentName.ALIGNER, message="Aligning claims") as step:
            step.set_inputs(len(claims))
            ctx = RunContext(provider=self.provider, settings=self.settings, step=step)
            groups = self.aligner.run(claims, ctx)
            multi = sum(1 for g in groups if len(g.claim_ids) > 1)
            step.note(f"{multi} cross-source groups, {len(groups) - multi} single-source")
            return groups

    def _judge(self, result: AnalysisResult, tracer: Tracer) -> list[Finding]:
        with tracer.step(AgentName.JUDGE, message="Judging groups") as step:
            claims = {c.claim_id: c for c in result.claims}
            tasks = [
                JudgeTask(
                    group=group,
                    claims=[claims[i] for i in group.claim_ids if i in claims],
                    documents=result.documents,
                )
                for group in result.groups
            ]
            step.set_inputs(len(tasks))
            ctx = RunContext(provider=self.provider, settings=self.settings, step=step)

            def judge_one(task: JudgeTask) -> list[Finding]:
                try:
                    return self.judge.run(task, ctx)
                except Exception as exc:  # noqa: BLE001 - one group must not sink the run
                    logger.warning("judge failed on %s: %s", task.group.group_id, exc)
                    step.increment("groups_failed")
                    return []

            findings = [f for batch in self._map(judge_one, tasks) for f in batch]
            failed = int(step.snapshot_detail().get("groups_failed", 0))
            if failed:
                result.warnings.append(
                    f"{failed} of {len(tasks)} subjects could not be judged (the "
                    "model was unavailable); their findings are missing."
                )

            counts = _count_kinds(findings)
            step.detail(
                groups=len(tasks),
                groups_needing_judgement=sum(
                    1 for t in tasks if len({c.doc_id for c in t.claims}) > 1
                ),
                consensus=counts["CONSENSUS"],
                contradiction_candidates=counts["CONTRADICTION"],
                unique=counts["UNIQUE"],
            )
            step.set_outputs(len(findings))
            step.note(
                f"{counts['CONTRADICTION']} candidate contradictions, "
                f"{counts['CONSENSUS']} consensus, {counts['UNIQUE']} unique"
            )
            return findings

    def _verify(
        self,
        result: AnalysisResult,
        documents: list[IngestedDocument],
        tracer: Tracer,
    ) -> list[Finding]:
        with tracer.step(AgentName.VERIFIER, message="Verifying contradictions") as step:
            claims = {c.claim_id: c for c in result.claims}
            candidates = [f for f in result.findings if f.kind == "CONTRADICTION"]
            step.set_inputs(len(candidates))
            ctx = RunContext(provider=self.provider, settings=self.settings, step=step)

            def verify_one(finding: Finding) -> Finding:
                cited = [claims[i] for i in finding.claim_ids if i in claims]
                used = {c.doc_id for c in cited}
                task = VerificationTask(
                    finding=finding,
                    claims=cited,
                    documents=[d for d in documents if d.meta.doc_id in used],
                )
                return self.verifier.run(task, ctx)

            verified = {f.finding_id: f for f in self._map(verify_one, candidates)}
            findings = [verified.get(f.finding_id, f) for f in result.findings]

            # Same clash, found under two aligned subjects ("jewellery demand"
            # and "jewellery demand tonnage"): if two live hard contradictions
            # cite exactly the same paragraphs of the same documents, they are
            # one disagreement and one card. Exact location sets, not overlap:
            # two different clashes can share one paragraph of one source; and
            # clashes about different stated periods stay apart even in one
            # paragraph (a quote that leaves the period unstated matches any).
            def same_place(f: Finding) -> frozenset | None:
                if (
                    f.kind != "CONTRADICTION"
                    or f.contradiction_type not in HARD_TYPES
                    or f.verifier_status not in ("CONFIRMED", "NOT_CHECKED")
                ):
                    return None
                return frozenset(
                    (claims[i].doc_id, claims[i].paragraph_index) for i in f.claim_ids if i in claims
                )

            def same_period(a: Finding, b: Finding) -> bool:
                cited = lambda f: [claims[i] for i in f.claim_ids if i in claims]  # noqa: E731
                return periods_compatible(periods(cited(a)), periods(cited(b)))

            before = len(findings)
            findings = merge_findings(findings, claims, same_place, same_period)
            if before > len(findings):
                step.detail(duplicates_merged=before - len(findings))

            statuses = {"CONFIRMED": 0, "DOWNGRADED": 0, "REJECTED": 0, "NOT_CHECKED": 0}
            for f in findings:
                if f.kind == "CONTRADICTION":
                    statuses[f.verifier_status] += 1
            step.detail(
                candidates=len(candidates),
                confirmed=statuses["CONFIRMED"],
                downgraded=statuses["DOWNGRADED"],
                rejected=statuses["REJECTED"],
                not_checked=statuses["NOT_CHECKED"],
            )
            step.set_outputs(statuses["CONFIRMED"])
            if statuses["NOT_CHECKED"]:
                result.warnings.append(
                    f"{statuses['NOT_CHECKED']} contradiction(s) could not be "
                    "verified and are shown as unverified."
                )
            step.note(
                f"{len(candidates)} candidates: {statuses['CONFIRMED']} confirmed, "
                f"{statuses['DOWNGRADED']} downgraded, {statuses['REJECTED']} rejected"
                + (f", {statuses['NOT_CHECKED']} unchecked" if statuses["NOT_CHECKED"] else "")
            )
            return findings

    def rerun_report(self, result: AnalysisResult) -> AnalysisResult:
        """Run only the reporter again on a finished result (e.g. after a 503)."""
        old = [s for s in result.trace if s.agent is AgentName.REPORTER]
        result.trace = [s for s in result.trace if s.agent is not AgentName.REPORTER]
        result.warnings = [w for w in result.warnings if "without the model" not in w]
        tracer = Tracer()
        self._report(result, tracer)
        (step,) = tracer.snapshot()
        step.step_index = old[0].step_index if old else len(result.trace)
        result.trace.append(step)
        return result

    def _report(self, result: AnalysisResult, tracer: Tracer) -> None:
        with tracer.step(AgentName.REPORTER, message="Writing the report") as step:
            ctx = RunContext(provider=self.provider, settings=self.settings, step=step)
            report = self.reporter.run(result, ctx)
            result.executive_summary = report.executive_summary
            result.takeaways = report.takeaways
            result.matrix = report.matrix
            result.warnings.extend(report.warnings)
            step.set_outputs(len(report.takeaways))
            step.note(
                f"{len(report.takeaways)} takeaways, {len(report.matrix)} matrix rows"
                + (" (plain fallback)" if report.used_fallback else "")
            )

    # -- helpers -------------------------------------------------------------

    def _map(self, fn: Callable[[T], R], items: list[T]) -> list[R]:
        """Run ``fn`` over ``items`` concurrently, preserving order."""
        if not items:
            return []
        workers = max(1, min(self.settings.max_concurrency, len(items)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(fn, items))

    # -- completion --------------------------------------------------------

    @staticmethod
    def _finish(
        result: AnalysisResult, tracer: Tracer, publish: Callable[[], None]
    ) -> AnalysisResult:
        result.status = AnalysisStatus.COMPLETE
        result.completed_at = datetime.now(timezone.utc)
        publish()
        return result


def _count_kinds(findings: list[Finding]) -> dict[str, int]:
    counts = {"CONSENSUS": 0, "CONTRADICTION": 0, "UNIQUE": 0}
    for f in findings:
        counts[f.kind] += 1
    return counts


def _label(doc: IngestedDocument) -> str:
    return doc.meta.source_name or doc.meta.title or doc.meta.doc_id
