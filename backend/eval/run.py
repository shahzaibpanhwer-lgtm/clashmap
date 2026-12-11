"""Score the pipeline against the labelled answer key.

    python -m backend.eval.run                       # one live run
    python -m backend.eval.run --runs 3              # average over 3 runs
    python -m backend.eval.run --save-dir runs/      # keep each result
    python -m backend.eval.run --from-file runs/*.json   # re-score, no API calls
    python -m backend.eval.run --suite copper_2027        # another labelled suite
    python -m backend.eval.run --baseline                 # one-prompt LLM, same scorer
    python -m backend.eval.run --model gemini-3.5-flash-lite   # every agent on one model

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

from backend.config import get_settings
from backend.eval.baseline import audit_claims, grounded_only, run_baseline
from backend.eval.coverage import measure_coverage
from backend.eval.metrics import EvalReport, evaluate
from backend.ingest.sample_data import SUITES, load_suite
from backend.llm.provider import get_provider
from backend.models.schemas import AnalysisResult, AnalysisStatus, IngestedDocument
from backend.pipeline.orchestrator import Pipeline

AGENT_MODELS = ("extractor_model", "aligner_model", "judge_model", "verifier_model", "reporter_model")

TICK, CROSS = "PASS", "FAIL"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m backend.eval.run")
    parser.add_argument("--runs", type=int, default=1, help="live pipeline runs to average")
    parser.add_argument("--from-file", nargs="+", type=Path, help="score saved results instead")
    parser.add_argument("--save-dir", type=Path, help="save each run's AnalysisResult here")
    parser.add_argument("--json", type=Path, help="write a machine-readable summary")
    parser.add_argument("--suite", default="gold_2027", choices=list(SUITES), help="labelled suite")
    parser.add_argument("--baseline", action="store_true", help="score the one-prompt baseline instead")
    parser.add_argument("--model", help="model for the baseline, or for every pipeline agent")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def settings_for(args: argparse.Namespace):
    settings = get_settings()
    if args.model:
        settings = settings.model_copy(update={name: args.model for name in AGENT_MODELS})
    return settings


def collect(args: argparse.Namespace, documents: list[IngestedDocument]) -> list[AnalysisResult]:
    if args.from_file:
        return [AnalysisResult.model_validate_json(p.read_text()) for p in args.from_file]

    settings = settings_for(args)
    label = "baseline" if args.baseline else "pipeline"
    results = []
    for n in range(1, args.runs + 1):
        print(f"{label} run {n}/{args.runs} on {args.suite} ...", file=sys.stderr, flush=True)
        if args.baseline:
            model = args.model or settings.judge_model
            try:
                run = run_baseline(documents, get_provider(settings), model, topic=args.suite)
            except Exception as exc:  # noqa: BLE001 - report and keep going
                print(f"  run {n} FAILED: {exc}", file=sys.stderr)
                continue
            result = run.result
            result.warnings.append(
                f"baseline: model {run.usage.model}, {run.seconds:.1f}s, "
                f"{run.usage.prompt_tokens} prompt + {run.usage.output_tokens} output tokens"
            )
        else:
            result = Pipeline(settings=settings).run(documents, topic=args.suite)
        if result.status is AnalysisStatus.FAILED:
            print(f"  run {n} FAILED: {result.error}", file=sys.stderr)
        if args.save_dir:
            args.save_dir.mkdir(parents=True, exist_ok=True)
            path = args.save_dir / f"{label}_{args.suite}_{result.analysis_id}.json"
            path.write_text(result.model_dump_json(indent=2))
            print(f"  saved {path}", file=sys.stderr)
        results.append(result)
    return results


def is_baseline(result: AnalysisResult) -> bool:
    return result.analysis_id.startswith("baseline-")


def cost(result: AnalysisResult) -> tuple[int, int, float]:
    """Prompt tokens, output tokens and wall-clock seconds of one run."""
    if is_baseline(result):
        import re

        for w in result.warnings:
            m = re.search(r"([\d.]+)s, (\d+) prompt \+ (\d+) output", w)
            if m:
                return int(m.group(2)), int(m.group(3)), float(m.group(1))
        return 0, 0, 0.0
    prompt = sum(t.prompt_tokens or 0 for t in result.trace)
    output = sum(t.output_tokens or 0 for t in result.trace)
    seconds = (
        (result.completed_at - result.created_at).total_seconds() if result.completed_at else 0.0
    )
    return prompt, output, seconds


def pct(x: float) -> str:
    return f"{x:5.0%}"


def render_one(
    report: EvalReport, result: AnalysisResult, key: dict, grounded: EvalReport, quotes
) -> str:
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

    lines.append(
        f"\nQuotes checked strictly against the sources: {quotes.total}  "
        f"exact {quotes.exact}  wrong source {quotes.count('wrong_source')}  "
        f"reworded {quotes.count('close')}  not found {quotes.count('not_found')}"
    )
    for c in quotes.checks:
        if c.status != "exact":
            lines.append(f"  {c.status:<12} [{c.claimed_doc}] \"{c.quote[:90]}\"")
    g = grounded.after
    lines.append(
        f"Counting only findings whose quotes are all exact: precision {pct(g.precision)}  "
        f"recall {pct(g.recall)}  asserted {g.asserted}"
    )
    return "\n".join(lines)


def summarize(rows: list[tuple[AnalysisResult, EvalReport, EvalReport, object]]) -> dict:
    reports = [r for _, r, _, _ in rows]
    grounded = [g for _, _, g, _ in rows]
    audits = [q for _, _, _, q in rows]
    costs = [cost(res) for res, _, _, _ in rows]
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
        "consensus_found": mean(sum(o.passed for o in r.consensus) for r in reports),
        "consensus_total": len(reports[0].consensus) if reports else 0,
        "unique_found": mean(sum(o.passed for o in r.unique) for r in reports),
        "unique_total": len(reports[0].unique) if reports else 0,
        "candidates": mean(r.candidates for r in reports),
        "grounded_precision": mean(g.after.precision for g in grounded),
        "grounded_recall": mean(g.after.recall for g in grounded),
        "quotes": mean(q.total for q in audits),
        "quotes_exact_share": mean(q.exact / q.total if q.total else 1.0 for q in audits),
        "quotes_not_found": mean(q.count("not_found") for q in audits),
        "quotes_wrong_source": mean(q.count("wrong_source") for q in audits),
        "quotes_reworded": mean(q.count("close") for q in audits),
        "prompt_tokens": mean(c[0] for c in costs),
        "output_tokens": mean(c[1] for c in costs),
        "seconds": mean(c[2] for c in costs),
        "per_run_recall_after": [r.after.recall for r in reports],
        "per_run_precision_after": [r.after.precision for r in reports],
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING)
    documents, key = load_suite(args.suite)

    results = collect(args, documents)
    rows = []
    for r in results:
        if r.status is not AnalysisStatus.COMPLETE:
            continue
        quotes = audit_claims(r, documents)
        rows.append((r, evaluate(r, key), evaluate(grounded_only(r, quotes), key), quotes))
    if not rows:
        print("no completed runs to score", file=sys.stderr)
        return 1

    for n, (result, report, grounded, quotes) in enumerate(rows, 1):
        print(f"\n{'=' * 78}\nRUN {n}  ·  analysis {result.analysis_id}\n{'=' * 78}")
        print(render_one(report, result, key, grounded, quotes))

    s = summarize(rows)
    system = "one-prompt baseline" if is_baseline(rows[0][0]) else "ClashMap pipeline"
    print(f"\n{'=' * 78}\nFOR THE SLIDE  ({system}, {s['runs']} run{'s' if s['runs'] > 1 else ''}, "
          f"{args.suite})\n{'=' * 78}")
    print(f"  Precision      {s['precision_before']:.0%}  ->  {s['precision_after']:.0%}   (before -> after verifier)")
    print(f"  Recall         {s['recall_before']:.0%}  ->  {s['recall_after']:.0%}")
    print(f"  False alarms   {s['false_positives_before']:.1f}  ->  {s['false_positives_after']:.1f}   "
          f"(verifier removed {s['false_positives_removed']:.1f} per run)")
    print(f"  Traps caught   {s['traps_caught']:.1f} / {s['traps_total']}")
    print(f"  Consensus      {s['consensus_found']:.1f} / {s['consensus_total']}   "
          f"Unique {s['unique_found']:.1f} / {s['unique_total']}")
    print(f"  Quotes exact   {s['quotes_exact_share']:.0%} of {s['quotes']:.0f}   "
          f"(not found {s['quotes_not_found']:.1f}, wrong source {s['quotes_wrong_source']:.1f}, "
          f"reworded {s['quotes_reworded']:.1f})")
    print(f"  Grounded only  precision {s['grounded_precision']:.0%}  recall {s['grounded_recall']:.0%}")
    print(f"  Cost           {s['prompt_tokens']:.0f} prompt + {s['output_tokens']:.0f} output tokens, "
          f"{s['seconds']:.0f}s")

    if args.json:
        s["system"] = system
        s["suite"] = args.suite
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(s, indent=2))
        print(f"\nsummary -> {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
