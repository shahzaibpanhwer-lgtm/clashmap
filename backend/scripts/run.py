"""Run the ClashMap pipeline from the command line.

    python -m backend.scripts.run                          # bundled gold sample
    python -m backend.scripts.run --files a.pdf b.md c.txt # your own documents
    python -m backend.scripts.run --stop-after extractor   # just the claims
    python -m backend.scripts.run --save out.json          # keep the full result
"""

from __future__ import annotations

import argparse
import logging
import sys
import textwrap
from pathlib import Path

from backend.ingest.parsers import parse_file
from backend.ingest.sample_data import available_topics, load_sample
from backend.models.schemas import AgentName, AnalysisResult, AnalysisStatus
from backend.pipeline.orchestrator import STAGES, Pipeline

STAGE_NAMES = {s.value: s for s in STAGES}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m backend.scripts.run")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--sample", default="gold_2027", help=f"one of {available_topics()}")
    source.add_argument("--files", nargs="+", type=Path, help="2-4 documents to compare")
    parser.add_argument(
        "--stop-after", choices=sorted(STAGE_NAMES), help="stop after this stage"
    )
    parser.add_argument("--save", type=Path, help="write the full AnalysisResult as JSON")
    parser.add_argument("-v", "--verbose", action="store_true", help="show agent logs")
    return parser.parse_args(argv)


def print_report(result: AnalysisResult) -> None:
    if not result.executive_summary:
        return
    print(f"\n{'=' * 72}\nREPORT\n{'=' * 72}")
    print(textwrap.fill(result.executive_summary, 72))
    for t in result.takeaways:
        print(textwrap.fill(f"{t.rank}. {t.text}  [{', '.join(t.finding_ids)}]", 72,
                            subsequent_indent="   "))


def print_result(result: AnalysisResult) -> None:
    claims = {c.claim_id: c for c in result.claims}

    print(f"\n{'=' * 72}\nCLAIMS ({len(result.claims)})\n{'=' * 72}")
    for doc in result.documents:
        mine = [c for c in result.claims if c.doc_id == doc.doc_id]
        print(f"\n{doc.doc_id}  ·  {doc.source_name or doc.title}  ·  {doc.published}  ·  {len(mine)} claims")
        for c in mine:
            facets = []
            if c.norm_value is not None:
                facets.append(f"{c.norm_value:g} {c.norm_unit}")
            if c.time_ref:
                facets.append(f"time={c.time_ref}")
            if c.conditions:
                facets.append(f"IF {c.conditions}")
            tail = f"   [{'; '.join(facets)}]" if facets else ""
            print(f"  {c.claim_id}  p{c.paragraph_index:<2} {c.subject}{tail}")

    if result.groups:
        multi = [g for g in result.groups if len(g.claim_ids) > 1]
        single = [g for g in result.groups if len(g.claim_ids) == 1]
        print(f"\n{'=' * 72}\nGROUPS ({len(multi)} cross-source, {len(single)} single-source)\n{'=' * 72}")
        for g in sorted(multi, key=lambda g: -len(g.claim_ids)):
            sources = sorted({claims[i].doc_id for i in g.claim_ids})
            how = "confirmed" if g.confirmed_by_llm else "re-clustered"
            print(f"\n  {g.subject}   ({len(sources)} sources, {how}, sim={g.similarity or 0:.2f})")
            for cid in g.claim_ids:
                c = claims[cid]
                print(f"     {c.doc_id:<14} \"{c.quote[:78]}\"")

    if result.findings:
        print_findings(result)

    print(f"\n{'=' * 72}\nTRACE\n{'=' * 72}")
    for step in result.trace:
        tokens = (
            f"  tok {step.prompt_tokens or 0}/{step.output_tokens or 0}"
            if step.llm_calls
            else ""
        )
        print(
            f"  {step.agent.value:<10} {step.status:<6} {step.duration_ms or 0:>6}ms"
            f"  in={step.inputs_count:<3} out={step.outputs_count:<3}"
            f"  llm={step.llm_calls:<2} retries={step.retries}{tokens}"
        )
        if step.message:
            print(f"             {step.message}")
        for key, value in step.detail.items():
            print(f"             · {key}: {value}")


STATUS_MARK = {
    "CONFIRMED": "CONFIRMED ",
    "DOWNGRADED": "DOWNGRADED",
    "REJECTED": "REJECTED  ",
    "NOT_CHECKED": "UNCHECKED ",
}


def print_findings(result: AnalysisResult) -> None:
    claims = {c.claim_id: c for c in result.claims}
    candidates = [f for f in result.findings if f.kind == "CONTRADICTION"]
    consensus = [f for f in result.findings if f.kind == "CONSENSUS"]
    unique = [f for f in result.findings if f.kind == "UNIQUE"]

    print(f"\n{'=' * 72}\nCONTRADICTION CANDIDATES ({len(candidates)}) -> verifier\n{'=' * 72}")
    order = {"CONFIRMED": 0, "DOWNGRADED": 1, "NOT_CHECKED": 2, "REJECTED": 3}
    for f in sorted(candidates, key=lambda f: (order[f.verifier_status], -f.confidence)):
        judged = f.original_contradiction_type or f.contradiction_type
        final = f.contradiction_type
        retyped = f" -> {final}" if judged != final else ""
        print(
            f"\n  [{STATUS_MARK[f.verifier_status]}] {f.subject}"
            f"\n      judge: {judged} @ {f.original_confidence if f.original_confidence is not None else f.confidence:.2f}"
            f"{retyped}   verifier conf: {f.confidence:.2f}"
        )
        for cid in f.claim_ids:
            c = claims.get(cid)
            if c:
                print(f"      {c.doc_id:<14} \"{c.quote[:70]}\"")
        if f.verifier_reason:
            print(f"      why: {f.verifier_reason}")

    print(f"\n{'=' * 72}\nCONSENSUS ({len(consensus)})\n{'=' * 72}")
    for f in consensus:
        docs = sorted({claims[i].doc_id for i in f.claim_ids if i in claims})
        print(f"  {f.subject}  ({len(docs)} sources)  conf {f.confidence:.2f}")

    print(f"\n{'=' * 72}\nUNIQUE ({len(unique)})\n{'=' * 72}")
    for f in unique:
        c = claims.get(f.claim_ids[0])
        if c:
            print(f"  {c.doc_id:<14} {c.subject}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.files:
        documents = [parse_file(p) for p in args.files]
        topic = None
    else:
        documents = load_sample(args.sample)
        topic = args.sample

    result = Pipeline().run(
        documents,
        topic=topic,
        stop_after=STAGE_NAMES.get(args.stop_after) if args.stop_after else None,
    )

    print_result(result)
    print_report(result)
    for warning in result.warnings:
        print(f"WARNING: {warning}", file=sys.stderr)

    if args.save:
        args.save.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        print(f"\nsaved -> {args.save}")

    if result.status is AnalysisStatus.FAILED:
        print(f"\nFAILED: {result.error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
