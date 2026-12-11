"""ClashMap as an ADK agent tree, built from the same agent classes.

Each pipeline stage becomes an ADK ``BaseAgent`` that reads the analysis from
the ADK session state, runs the unchanged ClashMap stage, and writes the
result back with an ``EventActions.state_delta``. A ``SequentialAgent`` chains
the six. Nothing is rewritten: the stage code, prompts, rate limits, fallback
and trace are the ones the FastAPI service uses, so the two cannot drift.

State keys (JSON-serialisable, so any ADK session service can hold them):

* ``clashmap:documents`` -- the parsed documents.
* ``clashmap:result`` -- the ``AnalysisResult`` so far, trace included.

The first agent also accepts a sample topic as the user message (for example
``gold_2027``), so ``adk web`` can run an analysis from its chat box.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Callable

from google.adk.agents import BaseAgent, InvocationContext, SequentialAgent
from google.adk.events import Event, EventActions
from google.genai import types
from pydantic import ConfigDict, Field

from backend.ingest.sample_data import available_topics, load_sample
from backend.models.schemas import AgentName, AnalysisResult, AnalysisStatus, IngestedDocument
from backend.pipeline.orchestrator import Pipeline
from backend.pipeline.trace import Tracer

DOCUMENTS = "clashmap:documents"
RESULT = "clashmap:result"

#: The stage each ADK agent runs, and how it reports what it did.
STAGES: list[tuple[AgentName, str]] = [
    (AgentName.INGEST, "Parses the documents into addressable paragraphs."),
    (AgentName.EXTRACTOR, "Extracts atomic claims with verbatim quotes."),
    (AgentName.ALIGNER, "Groups claims about the same subject across sources."),
    (AgentName.JUDGE, "Flags agreements and candidate contradictions."),
    (AgentName.VERIFIER, "Re-checks every candidate and overrules false alarms."),
    (AgentName.REPORTER, "Writes the summary and takeaways from verified findings."),
]


def _summary(stage: AgentName, result: AnalysisResult) -> str:
    step = result.trace[-1] if result.trace else None
    note = step.message if step else ""
    if stage is AgentName.VERIFIER:
        counts: dict[str, int] = {}
        for f in result.findings:
            if f.kind == "CONTRADICTION":
                counts[f.verifier_status] = counts.get(f.verifier_status, 0) + 1
        note = ", ".join(f"{n} {status.lower()}" for status, n in sorted(counts.items())) or note
    if stage is AgentName.REPORTER:
        note = result.executive_summary
    return f"{stage.value}: {note}".strip()


class StageAgent(BaseAgent):
    """One ClashMap stage, run inside ADK."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    stage: AgentName
    pipeline_factory: Callable[[], Pipeline] = Field(exclude=True)

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        state = ctx.session.state
        pipeline = self.pipeline_factory()

        if DOCUMENTS in state:
            documents = [IngestedDocument.model_validate(d) for d in state[DOCUMENTS]]
            topic = state.get(RESULT, {}).get("topic")
        else:
            topic = _topic_from(ctx)
            documents = load_sample(topic)
        if RESULT in state:
            result = AnalysisResult.model_validate(state[RESULT])
        else:
            result = AnalysisResult(
                analysis_id=uuid.uuid4().hex[:12], status=AnalysisStatus.RUNNING,
                topic=topic, documents=[d.meta for d in documents],
            )

        tracer = Tracer.resume(result.trace)
        await asyncio.to_thread(self._run_stage, pipeline, documents, result, tracer)
        result.trace = tracer.snapshot()
        if self.stage is AgentName.REPORTER:
            result.status = AnalysisStatus.COMPLETE
            result.completed_at = datetime.now(timezone.utc)

        delta: dict[str, Any] = {RESULT: result.model_dump(mode="json")}
        if DOCUMENTS not in state:
            delta[DOCUMENTS] = [d.model_dump(mode="json") for d in documents]
        yield Event(
            author=self.name,
            invocation_id=ctx.invocation_id,
            content=types.Content(role="model", parts=[types.Part(text=_summary(self.stage, result))]),
            actions=EventActions(state_delta=delta),
        )

    def _run_stage(self, pipeline: Pipeline, documents, result: AnalysisResult, tracer: Tracer) -> None:
        stage = self.stage
        if stage is AgentName.INGEST:
            pipeline._ingest(documents, tracer)
        elif stage is AgentName.EXTRACTOR:
            result.claims = pipeline._extract(documents, tracer, result)
        elif stage is AgentName.ALIGNER:
            result.groups = pipeline._align(result.claims, tracer)
        elif stage is AgentName.JUDGE:
            result.findings = pipeline._judge(result, tracer)
        elif stage is AgentName.VERIFIER:
            result.findings = pipeline._verify(result, documents, tracer)
        else:
            pipeline._report(result, tracer)


def _topic_from(ctx: InvocationContext) -> str:
    text = ""
    if ctx.user_content and ctx.user_content.parts:
        text = " ".join(p.text or "" for p in ctx.user_content.parts).strip()
    topics = available_topics()
    for topic in topics:
        if topic in text:
            return topic
    raise ValueError(f"Name a sample topic to analyse: {', '.join(topics)}.")


def build_root_agent(pipeline_factory: Callable[[], Pipeline] | None = None) -> SequentialAgent:
    """The six stages as one ADK SequentialAgent."""
    cache: list[Pipeline] = []

    def shared() -> Pipeline:
        if not cache:
            cache.append(Pipeline())
        return cache[0]

    factory = pipeline_factory or shared
    return SequentialAgent(
        name="clashmap",
        description=(
            "Compares 2 to 4 documents on one topic: extracts claims, aligns them, "
            "judges agreements and contradictions, verifies each contradiction, "
            "and reports only verified findings."
        ),
        sub_agents=[
            StageAgent(name=stage.value, description=role, stage=stage, pipeline_factory=factory)
            for stage, role in STAGES
        ],
    )
