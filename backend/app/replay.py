"""Replay a recorded run: demo insurance against free-tier quota and outages.

A recording is a real, complete pipeline run saved with its documents. A
replay re-emits it stage by stage, so the live pipeline view behaves exactly as
it does for a live run: each agent appears as RUNNING, then finishes and
reveals its output. Findings first appear as the judge left them and are
then changed by the verifier, which is the moment the demo is about.

A replay is never passed off as live: ``mode`` is "replay", ``replay_of``
names the recorded run, and the recorded durations and token counts are kept
as they were measured.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from pydantic import BaseModel

from backend.models.schemas import (
    AgentName,
    AnalysisResult,
    AnalysisStatus,
    Finding,
    IngestedDocument,
)
from backend.storage.base import check_id

RECORDINGS_DIR = Path(__file__).resolve().parents[1] / "demo" / "recordings"

#: Even a stage that took 40ms live stays on screen long enough to be seen.
MIN_STEP_SECONDS = 0.4


class Recording(BaseModel):
    recorded_at: datetime
    topic: str
    result: AnalysisResult
    documents: list[IngestedDocument]


def recording_path(topic: str, directory: Path = RECORDINGS_DIR) -> Path:
    return Path(directory) / f"{check_id(topic, 'topic')}.json"


def load_recording(topic: str, directory: Path = RECORDINGS_DIR) -> Recording | None:
    path = recording_path(topic, directory)
    if not path.exists():
        return None
    return Recording.model_validate_json(path.read_text(encoding="utf-8"))


def save_recording(recording: Recording, directory: Path = RECORDINGS_DIR) -> Path:
    path = recording_path(recording.topic, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(recording.model_dump_json(indent=1), encoding="utf-8")
    return path


def as_judged(findings: list[Finding]) -> list[Finding]:
    """Findings as the judge left them, before the verifier ruled."""
    judged = []
    for f in findings:
        if f.kind != "CONTRADICTION":
            judged.append(f)
            continue
        judged.append(
            f.model_copy(
                update={
                    "contradiction_type": f.original_contradiction_type or f.contradiction_type,
                    "confidence": (
                        f.original_confidence
                        if f.original_confidence is not None
                        else f.confidence
                    ),
                    "verifier_status": "NOT_CHECKED",
                    "verifier_reason": None,
                    "original_contradiction_type": None,
                    "original_confidence": None,
                }
            )
        )
    return judged


def replay(
    recording: Recording,
    analysis_id: str,
    publish: Callable[[AnalysisResult], None],
    *,
    seconds: float = 12.0,
    sleep: Callable[[float], None] = time.sleep,
) -> AnalysisResult:
    """Re-emit ``recording`` through ``publish``, compressed to about ``seconds``."""
    source = recording.result
    steps = list(source.trace)
    total_ms = sum(s.duration_ms or 0 for s in steps) or 1
    scale = seconds * 1000 / total_ms

    out = AnalysisResult(
        analysis_id=analysis_id,
        status=AnalysisStatus.RUNNING,
        topic=source.topic,
        documents=source.documents,
        mode="replay",
        replay_of=source.analysis_id,
    )
    publish(out)

    def reveal(agent: AgentName) -> None:
        if agent is AgentName.EXTRACTOR:
            out.claims = source.claims
        elif agent is AgentName.ALIGNER:
            out.groups = source.groups
        elif agent is AgentName.JUDGE:
            out.findings = as_judged(source.findings)
        elif agent is AgentName.VERIFIER:
            out.findings = source.findings
        elif agent is AgentName.REPORTER:
            out.executive_summary = source.executive_summary
            out.takeaways = source.takeaways
            out.matrix = source.matrix

    done = []
    for step in steps:
        started = datetime.now(timezone.utc)
        running = step.model_copy(
            update={"status": "RUNNING", "started_at": started,
                    "finished_at": None, "duration_ms": None}
        )
        out.trace = done + [running]
        publish(out)

        sleep(max(MIN_STEP_SECONDS, (step.duration_ms or 0) * scale / 1000))

        # Keep the measured duration: the replay is fast, the run was not.
        done.append(step.model_copy(update={"started_at": started,
                                            "finished_at": datetime.now(timezone.utc)}))
        reveal(step.agent)
        out.trace = list(done)
        publish(out)

    # Whatever the recording holds is shown in full at the end.
    out.claims, out.groups, out.findings = source.claims, source.groups, source.findings
    out.executive_summary, out.takeaways = source.executive_summary, source.takeaways
    out.matrix, out.warnings = source.matrix, list(source.warnings)
    out.status, out.error = source.status, source.error
    out.completed_at = datetime.now(timezone.utc)
    publish(out)
    return out
