"""List the Gemini models your API key can actually serve.

Model IDs change often, so never trust a hardcoded default. Run this before a
demo and align .env to whatever it prints:

    python -m backend.scripts.list_models
"""

from __future__ import annotations

import sys

from backend.config import get_settings


def main() -> int:
    settings = get_settings()
    try:
        import google.genai  # noqa: F401 - only checks the SDK is installed
    except ImportError:
        print("google-genai is not installed: pip install -e .", file=sys.stderr)
        return 2

    from backend.llm.provider import make_client

    client = make_client(settings)

    try:
        models = list(client.models.list())
    except Exception as exc:  # noqa: BLE001 - this script's whole job is to report
        print(f"Could not list models: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(
            "\nCheck that GEMINI_API_KEY is set, or that a network secret for\n"
            "generativelanguage.googleapis.com (header x-goog-api-key) exists.",
            file=sys.stderr,
        )
        return 1

    generate, embed = [], []
    for m in models:
        actions = set(getattr(m, "supported_actions", None) or [])
        (embed if "embedContent" in actions else generate).append(m)

    print(f"{len(models)} models visible to this key\n")
    print("== generation ==")
    for m in sorted(generate, key=lambda m: m.name or ""):
        print(f"  {(m.name or '').removeprefix('models/'):<40} {m.display_name or ''}")
    print("\n== embeddings ==")
    for m in sorted(embed, key=lambda m: m.name or ""):
        print(f"  {(m.name or '').removeprefix('models/'):<40} {m.display_name or ''}")

    configured = {
        "EXTRACTOR_MODEL": settings.extractor_model,
        "ALIGNER_MODEL": settings.aligner_model,
        "JUDGE_MODEL": settings.judge_model,
        "VERIFIER_MODEL": settings.verifier_model,
        "REPORTER_MODEL": settings.reporter_model,
        "EMBEDDING_MODEL": settings.embedding_model,
    }
    available = {(m.name or "").removeprefix("models/") for m in models}
    print("\n== your .env ==")
    bad = 0
    for env_name, value in configured.items():
        ok = value in available
        bad += not ok
        print(f"  {'OK  ' if ok else 'MISS'} {env_name}={value}")
    if bad:
        print(f"\n{bad} configured model(s) not available to this key. Fix .env.")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
