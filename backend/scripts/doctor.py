"""Why is the model failing? Run this from the repo root:

    python -m backend.scripts.doctor

Shows which API key is in use and where it came from (only its last four
characters), then makes one tiny call to every model in .env and prints the
real error for any that fail: a spent daily quota, an invalid key, a model
the key cannot use. Costs one short request per model.
"""

from __future__ import annotations

import os

from backend.config import BACKEND_ROOT, REPO_ROOT, get_settings


def _key_in(path) -> str | None:
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip().startswith("GEMINI_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def _tail(key: str | None) -> str:
    return f"...{key[-4:]}" if key else "(empty)"


def _explain(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "per day" in low:
        return "DAILY QUOTA USED UP for this key's project (free tier: wait for the reset, or use a billed key)"
    if "api key not valid" in low or "api_key_invalid" in low:
        return "INVALID KEY: copy it again from AI Studio"
    if "permission" in low or "403" in text:
        return "PERMISSION DENIED: the key's project cannot use this model or the API is not enabled"
    if "not found" in low or "404" in text:
        return "MODEL NOT FOUND for this key: change the model name in .env"
    if "per minute" in low or "429" in text:
        return "RATE LIMITED (per minute): wait a minute and retry"
    if "503" in text or "unavailable" in low:
        return "MODEL BUSY (503): temporary, retry in a minute"
    return text[:300]


def main() -> int:
    settings = get_settings()
    print("Where GEMINI_API_KEY comes from (highest priority first):")
    env = os.environ.get("GEMINI_API_KEY")
    print(f"  Windows/OS environment variable : {_tail(env) if env else 'not set'}")
    for path in (BACKEND_ROOT / ".env", REPO_ROOT / ".env"):
        key = _key_in(path)
        state = "file not present" if not path.exists() else _tail(key) if key is not None else "no GEMINI_API_KEY line"
        print(f"  {path}: {state}")
    print(f"  -> in use: {_tail(settings.gemini_api_key)}   backend: {settings.gemini_backend}")
    if env:
        print("  NOTE: the OS environment variable wins over every .env file.")

    from backend.llm.provider import make_client

    client = make_client(settings)
    models = dict.fromkeys(
        getattr(settings, name)
        for name in ("extractor_model", "aligner_model", "judge_model", "verifier_model",
                     "reporter_model", "ask_model")
    )
    fallbacks = [m.split(">")[-1].strip() for m in settings.model_fallbacks.split(",") if ">" in m]
    models.update(dict.fromkeys(fallbacks))

    print("\nOne tiny call per model:")
    ok = True
    for model in models:
        try:
            client.models.generate_content(model=model, contents="Reply with OK.")
            print(f"  OK    {model}")
        except Exception as exc:  # noqa: BLE001 - reporting is the point
            ok = False
            print(f"  FAIL  {model}: {_explain(exc)}")
    try:
        client.models.embed_content(model=settings.embedding_model, contents=["ok"])
        print(f"  OK    {settings.embedding_model} (embeddings)")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"  FAIL  {settings.embedding_model}: {_explain(exc)}")

    print("\nAll good: restart the backend and run again." if ok else
          "\nFix the FAIL lines above (often: put a working model in .env), then restart the backend.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
