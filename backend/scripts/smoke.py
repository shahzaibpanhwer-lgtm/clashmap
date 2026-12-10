"""Check that every configured model actually works, before a demo.

Exercises the two things the pipeline depends on -- structured JSON output and
embeddings -- against each model named in .env, and reports latency. Run this
after changing models, and once on the morning of the event.

    python -m backend.scripts.smoke
"""

from __future__ import annotations

import sys
import time

from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.llm.provider import GeminiProvider


class Probe(BaseModel):
    """A deliberately contradiction-shaped schema, like the real agents use."""

    verdict: str = Field(description="One of AGREE, CONTRADICT, UNIQUE")
    contradiction_type: str | None = Field(
        default=None, description="DIRECT, NUMERIC, TEMPORAL or CONDITIONAL"
    )
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str


PROMPT = """Source A says: "We forecast gold averaging $3,450/oz in 2027."
Source B says: "Our 2027 average gold price forecast is $2,900/oz."

Do these agree or contradict? Reply as JSON matching the schema."""


def main() -> int:
    settings = get_settings()
    provider = GeminiProvider(settings)

    lanes = [
        ("EXTRACTOR_MODEL", settings.extractor_model),
        ("ALIGNER_MODEL", settings.aligner_model),
        ("JUDGE_MODEL", settings.judge_model),
        ("VERIFIER_MODEL", settings.verifier_model),
        ("REPORTER_MODEL", settings.reporter_model),
    ]
    seen: dict[str, tuple[bool, str]] = {}
    failures = 0

    print("== structured output ==")
    for lane, model in lanes:
        if model in seen:
            ok, note = seen[model]
            print(f"  {'OK  ' if ok else 'FAIL'} {lane:<16} {model:<22} (same as above)")
            failures += not ok
            continue

        started = time.perf_counter()
        try:
            result = provider.generate_structured(
                prompt=PROMPT, schema=Probe, model=model
            )
            elapsed = (time.perf_counter() - started) * 1000
            probe = result.data
            note = (
                f"{elapsed:6.0f}ms  verdict={probe.verdict} "
                f"conf={probe.confidence:.2f} "
                f"tokens={result.usage.prompt_tokens}/{result.usage.output_tokens} "
                f"retries={result.usage.retries}"
            )
            ok = True
        except Exception as exc:  # noqa: BLE001 - reporting is the job
            note = f"{type(exc).__name__}: {str(exc)[:120]}"
            ok = False
            failures += 1
        seen[model] = (ok, note)
        print(f"  {'OK  ' if ok else 'FAIL'} {lane:<16} {model:<22} {note}")

    print("\n== embeddings ==")
    started = time.perf_counter()
    try:
        vectors = provider.embed(
            ["gold will rise in 2027", "gold will fall in 2027", "rates stay on hold"]
        )
        elapsed = (time.perf_counter() - started) * 1000
        dims = {len(v) for v in vectors}
        print(
            f"  OK   EMBEDDING_MODEL  {settings.embedding_model:<22} "
            f"{elapsed:6.0f}ms  {len(vectors)} vectors, dim={dims.pop()}"
        )

        # Sanity: opposite claims about the same subject must still sit closer
        # together than either does to an unrelated one, or blocking breaks.
        def cosine(a, b):
            dot = sum(x * y for x, y in zip(a, b))
            na = sum(x * x for x in a) ** 0.5
            nb = sum(y * y for y in b) ** 0.5
            return dot / (na * nb)

        same = cosine(vectors[0], vectors[1])
        other = cosine(vectors[0], vectors[2])
        print(f"       same-subject cos={same:.3f}  unrelated cos={other:.3f}")
        if same <= other:
            print("       WARNING: unrelated pair scored higher - check the model")
            failures += 1
    except Exception as exc:  # noqa: BLE001
        print(f"  FAIL EMBEDDING_MODEL  {type(exc).__name__}: {str(exc)[:120]}")
        failures += 1

    print(f"\n{'all good' if not failures else f'{failures} failure(s)'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
