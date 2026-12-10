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

    if args.save:
        args.save.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        print(f"\nsaved -> {args.save}")

    if result.status is AnalysisStatus.FAILED:
        print(f"\nFAILED: {result.error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
