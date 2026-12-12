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


def _key_format(key: str) -> str:
    if key.startswith("AIza"):
        return "standard Google API key"
    if key.startswith("AQ."):
        return "Gemini authorization key"
    return "unrecognized; verify this is the full AI Studio key"


def _explain(exc: Exception) -> str:
    from backend.llm.retry import describe_failure

    message = str(exc)
    if "ACCESS_TOKEN_TYPE_UNSUPPORTED" in message:
        return (
            "credential type is unsupported; use a Gemini API key from AI Studio, "
            "not an OAuth access token or another Google credential"
        )
    if "API key not valid" in message:
        return "Gemini rejected this API key; verify it is active and copied from AI Studio"
    if "getaddrinfo failed" in message or "NameResolutionError" in message:
        return "could not resolve the Gemini API host; check DNS, proxy, or network access"

    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", {}) if response is not None else {}
    code = getattr(exc, "code", getattr(response, "status_code", None))
    if code == 400 and "text/html" in headers.get("content-type", ""):
        return (
            "generic HTML 400 (not model-specific); verify the full, active "
            "Gemini API key was copied from AI Studio"
        )

    cause = describe_failure(exc)
    return cause if cause != "the model was unavailable" else message[:300]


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
    if settings.gemini_api_key.strip():
        print(f"  key format: {_key_format(settings.gemini_api_key.strip())}")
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
          "\nFix the credential or connectivity failure above, then restart the backend.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
