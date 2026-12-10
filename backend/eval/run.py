"""Score the pipeline against the labelled answer key.

    python -m backend.eval.run                       # one live run
    python -m backend.eval.run --runs 3              # average over 3 runs
    python -m backend.eval.run --save-dir runs/      # keep each result
    python -m backend.eval.run --from-file runs/*.json   # re-score, no API calls

Prints precision and recall before and after the verifier, what happened to
each planted trap, a per-type breakdown, and a block of numbers for the demo
slide. LLM output varies between runs, so quote multi-run averages where you
can.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from statistics import mean

from backend.eval.coverage import measure_coverage
from backend.eval.metrics import EvalReport, evaluate
from backend.ingest.sample_data import load_answer_key, load_sample
from backend.models.schemas import AnalysisResult, AnalysisStatus
from backend.pipeline.orchestrator import Pipeline

TICK, CROSS = "PASS", "FAIL"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m backend.eval.run")
    parser.add_argument("--runs", type=int, default=1, help="live pipeline runs to average")
    parser.add_argument("--from-file", nargs="+", type=Path, help="score saved results instead")
    parser.add_argument("--save-dir", type=Path, help="save each run's AnalysisResult here")
    parser.add_argument("--json", type=Path, help="write a machine-readable summary")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def collect(args: argparse.Namespace) -> list[AnalysisResult]:
    if args.from_file:
        return [AnalysisResult.model_validate_json(p.read_text()) for p in args.from_file]

    results = []
    for n in range(1, args.runs + 1):
        print(f"run {n}/{args.runs} ...", file=sys.stderr, flush=True)
        result = Pipeline().run(load_sample("gold_2027"), topic="gold_2027")
        if result.status is AnalysisStatus.FAILED:
            print(f"  run {n} FAILED: {result.error}", file=sys.stderr)
        if args.save_dir:
            args.save_dir.mkdir(parents=True, exist_ok=True)
            path = args.save_dir / f"run_{result.analysis_id}.json"
            path.write_text(result.model_dump_json(indent=2))
            print(f"  saved {path}", file=sys.stderr)
        results.append(result)
    return results


def pct(x: float) -> str:
    return f"{x:5.0%}"


def render_one(report: EvalReport, result: AnalysisResult, key: dict) -> str:
    lines: list[str] = []
    coverage = measure_coverage(result.claims, key)
    b, a = report.before, report.after

    lines.extend(f"WARNING: {w}" for w in result.warnings)
    lines.append(coverage.render())
    lines.append("")
    lines.append(f"Contradiction candidates from the judge: {report.candidates}  "
                 + "  ".join(f"{k.lower()}={v}" for k, v in sorted(report.statuses.items())))
    lines.append("")
    lines.append(f"{'':28}{'before verifier':>17}{'after verifier':>17}")
    lines.append(f"{'precision':28}{pct(b.precision):>17}{pct(a.precision):>17}")
    lines.append(f"{'recall':28}{pct(b.recall):>17}{pct(a.recall):>17}")
    lines.append(f"{'F1':28}{pct(b.f1):>17}{pct(a.f1):>17}")
    lines.append(f"{'asserted contradictions':28}{b.asserted:>17}{a.asserted:>17}")
    lines.append(f"{'false positives':28}{b.false_positives:>17}{a.false_positives:>17}")
    lines.append(f"-> verifier removed {report.false_positives_removed} false positive(s)"
                 + (f"; wrongly removed true: {', '.join(report.wrongly_removed)}" if report.wrongly_removed else ""))

    lines.append("\nTrue contradictions")
    for o in report.contradictions:
        lines.append(f"  {TICK if o.passed else CROSS}  {o.gt_id:<6} {o.expected_type:<12} {o.subject[:38]:<38}  {o.how}")
    lines.append("\nTraps (must NOT be shown as contradictions)")
    for o in report.traps:
        label = o.expected_type or "SCALE"
        lines.append(f"  {TICK if o.passed else CROSS}  {o.gt_id:<6} {label:<12} {o.subject[:38]:<38}  {o.how}")

    lines.append("\nPer type")
    for t in ("DIRECT", "NUMERIC"):
        rows = [o for o in report.contradictions if o.expected_type == t]
        lines.append(f"  {t:<12} true contradiction   kept {sum(o.passed for o in rows)}/{len(rows)}")
    for t, label in (("TEMPORAL", "TEMPORAL"), ("CONDITIONAL", "CONDITIONAL"), (None, "SCALE")):
        rows = [o for o in report.traps if o.expected_type == t]
        lines.append(f"  {label:<12} trap                 caught {sum(o.passed for o in rows)}/{len(rows)}")
    if report.type_checked:
        lines.append(f"  type assigned correctly on kept contradictions: {report.type_correct}/{report.type_checked}")

    found_c = sum(o.passed for o in report.consensus)
    found_u = sum(o.passed for o in report.unique)
    lines.append(f"\nConsensus found {found_c}/{len(report.consensus)}"
                 f"   Unique insights found {found_u}/{len(report.unique)}")
    missed = [o.gt_id for o in report.consensus + report.unique if not o.passed]
    if missed:
        lines.append(f"  missed: {', '.join(missed)}")
    return "\n".join(lines)


def summarize(reports: list[EvalReport]) -> dict:
    return {
        "runs": len(reports),
        "precision_before": mean(r.before.precision for r in reports),
        "precision_after": mean(r.after.precision for r in reports),
        "recall_before": mean(r.before.recall for r in reports),
        "recall_after": mean(r.after.recall for r in reports),
        "f1_before": mean(r.before.f1 for r in reports),
        "f1_after": mean(r.after.f1 for r in reports),
        "false_positives_before": mean(r.before.false_positives for r in reports),
        "false_positives_after": mean(r.after.false_positives for r in reports),
        "false_positives_removed": mean(r.false_positives_removed for r in reports),
        "traps_caught": mean(r.traps_passed for r in reports),
        "traps_total": len(reports[0].traps) if reports else 0,
        "candidates": mean(r.candidates for r in reports),
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING)
    key = load_answer_key()

    results = collect(args)
    scored = [(r, evaluate(r, key)) for r in results if r.status is AnalysisStatus.COMPLETE]
    if not scored:
        print("no completed runs to score", file=sys.stderr)
        return 1

    for n, (result, report) in enumerate(scored, 1):
        print(f"\n{'=' * 78}\nRUN {n}  ·  analysis {result.analysis_id}\n{'=' * 78}")
        print(render_one(report, result, key))

    summary = summarize([r for _, r in scored])
    s = summary
    print(f"\n{'=' * 78}\nFOR THE SLIDE  ({s['runs']} run{'s' if s['runs'] > 1 else ''}, gold_2027 labelled corpus)\n{'=' * 78}")
    print(f"  Precision      {s['precision_before']:.0%}  ->  {s['precision_after']:.0%}   (before -> after verifier)")
    print(f"  Recall         {s['recall_before']:.0%}  ->  {s['recall_after']:.0%}")
    print(f"  False alarms   {s['false_positives_before']:.1f}  ->  {s['false_positives_after']:.1f}   "
          f"(verifier removed {s['false_positives_removed']:.1f} per run)")
    print(f"  Traps caught   {s['traps_caught']:.1f} / {s['traps_total']}")

    if args.json:
        args.json.write_text(json.dumps(summary, indent=2))
        print(f"\nsummary -> {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
