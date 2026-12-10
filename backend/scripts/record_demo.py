"""Record a real run as the demo replay for a sample topic.

    python -m backend.scripts.record_demo                      # run live, then record
    python -m backend.scripts.record_demo --from-analysis ID   # record a stored run

Writes ``backend/demo/recordings/<topic>.json``, which the API replays with
``POST /api/analyses/sample/<topic>?mode=replay``.

A recording is what the audience sees when the network or quota fails, so it
is held to a bar: the run must be COMPLETE, carry no warnings, and, for the
labelled gold sample, catch every trap and keep every true contradiction.
``--force`` overrides that, loudly.
"""

from __future__ import annotations

import argparse
import logging
import sys

from backend.app.replay import RECORDINGS_DIR, Recording, save_recording
from backend.eval.metrics import evaluate
from backend.ingest.sample_data import load_answer_key, load_sample
from backend.models.schemas import AnalysisStatus
from backend.pipeline.orchestrator import Pipeline
from backend.storage import get_store


def problems(recording: Recording) -> list[str]:
    result = recording.result
    found: list[str] = []
    if result.status is not AnalysisStatus.COMPLETE:
        found.append(f"status is {result.status.value}: {result.error}")
    found.extend(f"warning: {w}" for w in result.warnings)
    if not result.executive_summary:
        found.append("no executive summary")
    if recording.topic == "gold_2027":
        report = evaluate(result, load_answer_key())
        found.extend(f"true contradiction {o.gt_id} not kept: {o.how}"
                     for o in report.contradictions if not o.passed)
        found.extend(f"trap {o.gt_id} not caught: {o.how}" for o in report.traps if not o.passed)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--topic", default="gold_2027")
    parser.add_argument("--from-analysis", metavar="ID",
                        help="record a run already in the store instead of running one")
    parser.add_argument("--redo-report", action="store_true",
                        help="re-run only the reporter first (e.g. it fell back after a 503)")
    parser.add_argument("--force", action="store_true", help="save even if checks fail")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)

    if args.from_analysis:
        store = get_store()
        result = store.get_result(args.from_analysis)
        documents = store.get_documents(args.from_analysis)
        if result is None or documents is None:
            print(f"no stored analysis {args.from_analysis!r}", file=sys.stderr)
            return 2
        if result.mode == "replay":
            print("that analysis is itself a replay; record a live run", file=sys.stderr)
            return 2
    else:
        documents = load_sample(args.topic)
        print(f"running the pipeline on {args.topic} (a few minutes on the free tier)...",
              file=sys.stderr)
        result = Pipeline().run(documents, topic=args.topic)

    if args.redo_report:
        print("re-running the reporter...", file=sys.stderr)
        result = Pipeline().rerun_report(result)
        if args.from_analysis:
            store.save_result(result)  # the stored run gets the better report too

    recording = Recording(recorded_at=result.completed_at or result.created_at,
                          topic=args.topic, result=result, documents=documents)
    issues = problems(recording)
    for issue in issues:
        print(f"  ! {issue}", file=sys.stderr)
    if issues and not args.force:
        print("not saved: fix the run or pass --force", file=sys.stderr)
        return 1

    path = save_recording(recording, RECORDINGS_DIR)
    print(f"recorded {result.analysis_id} -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
