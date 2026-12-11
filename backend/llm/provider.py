"""Gemini access: structured generation + embeddings.

Everything the agents need from an LLM goes through ``LLMProvider``. Agents
never touch the SDK directly, which keeps them unit-testable against
``FakeProvider`` and means a model/provider swap is a one-file change.

Two behaviours matter for the demo:

* **Structured output.** We pass a Pydantic model as the response schema, so we
  parse JSON rather than scraping prose.
* **Self-correction.** If the response still fails validation, we re-ask once
  with the validation error appended, and count the retry in the trace.
* **Model fallback.** When a model's *daily* quota is gone (free tier allows
  some models only 20 requests a day), waiting will not help. The model is
  marked exhausted for this process and the call moves to the configured
  fallback (``MODEL_FALLBACKS``). The swap is recorded in the trace, so a
  degraded run is visible rather than silent.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Sequence, TypeVar

from pydantic import BaseModel, ValidationError

from backend.config import Settings, get_settings
from backend.llm.ratelimit import RateLimiter, shared_limiter
from backend.llm.retry import is_daily_quota, retry_call

logger = logging.getLogger("clashmap.llm")

TModel = TypeVar("TModel", bound=BaseModel)

# In a proxied cloud session the real key is injected into the request header;
# the SDK still refuses to construct without something in its place.
PLACEHOLDER_KEY = "placeholder-key-injected-by-proxy"


def make_client(settings: Settings) -> Any:
    """Build the Gemini client for the configured backend.

    The same ``google-genai`` client speaks to both: the Gemini Developer API
    (an API key) and Vertex AI (Google Cloud credentials, no key). Everything
    above this function is identical for the two.
    """
    from google import genai

    if settings.use_vertex:
        project = settings.gcp_project_id.strip()
        if not project:
            raise RuntimeError(settings.llm_not_ready_reason)
        return genai.Client(
            vertexai=True, project=project, location=settings.vertex_location.strip()
        )
    return genai.Client(api_key=settings.gemini_api_key.strip() or PLACEHOLDER_KEY)


class LLMError(RuntimeError):
    """Raised when a call cannot be salvaged by retry or self-correction."""


@dataclass
class Usage:
    """Token accounting for one logical call (including any retry)."""

    prompt_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    retries: int = 0
    throttled_s: float = 0.0
    #: The model that actually answered.
    model: str = ""
    #: "requested -> used" when a daily quota forced a fallback.
    fallback: str | None = None


@dataclass
class StructuredResult:
    """A validated model plus what it cost."""

    data: Any
    usage: Usage = field(default_factory=Usage)


# -- daily-quota fallback ----------------------------------------------------

EMBEDDING_PRIMARY = "gemini-embedding-2"
EMBEDDING_FALLBACK = "gemini-embedding-001"

#: model -> when its daily quota was found spent. Entries expire, so a
#: long-running server tries the model again after the quota resets.
_exhausted: dict[str, float] = {}
_exhausted_lock = threading.Lock()
EXHAUSTION_TTL_S = 3600.0


def parse_fallbacks(spec: str) -> dict[str, str]:
    """``"a>b,b>c"`` -> ``{"a": "b", "b": "c"}``. Blank entries are ignored."""
    chain: dict[str, str] = {}
    for item in (spec or "").split(","):
        if ">" not in item:
            continue
        src, dst = (part.strip() for part in item.split(">", 1))
        if src and dst and src != dst:
            chain[src] = dst
    return chain


def mark_exhausted(model: str, now: float | None = None) -> None:
    with _exhausted_lock:
        _exhausted[model] = time.monotonic() if now is None else now


def is_exhausted(model: str, now: float | None = None) -> bool:
    with _exhausted_lock:
        since = _exhausted.get(model)
        if since is None:
            return False
        if (time.monotonic() if now is None else now) - since > EXHAUSTION_TTL_S:
            del _exhausted[model]
            return False
        return True


def reset_exhausted() -> None:
    """For tests, and for a long-lived server crossing the daily reset."""
    with _exhausted_lock:
        _exhausted.clear()


REPAIR_TEMPLATE = """Your previous response did not satisfy the required JSON schema.

Validation errors:
{errors}

Your previous response:
{previous}

Return ONLY corrected JSON matching the schema. Do not explain the fix."""


class LLMProvider(ABC):
    """Interface the agents program against."""

    @abstractmethod
    def generate_structured(
        self,
        *,
        prompt: str,
        schema: type[TModel],
        model: str,
        system_instruction: str | None = None,
        temperature: float = 0.0,
    ) -> StructuredResult: ...

    @abstractmethod
    def embed(
        self, texts: Sequence[str], *, model: str | None = None
    ) -> list[list[float]]: ...


class GeminiProvider(LLMProvider):
    """Real Gemini-backed provider."""

    #: Inputs per embed request. Modest, to stay inside request limits.
    EMBED_BATCH = 64

    def __init__(
        self, settings: Settings | None = None, limiter: RateLimiter | None = None
    ) -> None:
        self.settings = settings or get_settings()
        self.limiter = limiter or shared_limiter(
            self.settings.model_rpm, self.settings.default_rpm or None
        )
        self._client: Any = None
        self._client_lock = threading.Lock()
        self.fallbacks = parse_fallbacks(self.settings.model_fallbacks)
        # Embeddings have their own small daily quota (1,000 texts on the free
        # tier, about four long analyses). A second embedding model has a
        # separate one; a .env that predates it still gets the fallback.
        self.fallbacks.setdefault(EMBEDDING_PRIMARY, EMBEDDING_FALLBACK)
        #: The embedding model the last ``embed`` call actually used.
        self.last_embed_model: str | None = None

    def resolve_model(self, model: str) -> str:
        """Follow the fallback chain past any model whose daily quota is spent."""
        seen = {model}
        while is_exhausted(model) and model in self.fallbacks:
            nxt = self.fallbacks[model]
            if nxt in seen:  # misconfigured cycle: stop rather than loop
                break
            seen.add(nxt)
            model = nxt
        return model

    # -- client ------------------------------------------------------------

    @property
    def client(self) -> Any:
        """The shared Gemini client, built once even under concurrent first use.

        The lock matters: agents fan out across threads, and without it two
        threads can each build a client, one overwriting the other. The
        orphaned client's cleanup then closes the HTTP connection the first
        thread is still using ("client has been closed").
        """
        if self._client is not None:
            return self._client
        with self._client_lock:
            if self._client is not None:
                return self._client
            self._client = make_client(self.settings)
        return self._client

    # -- generation --------------------------------------------------------

    def generate_structured(
        self,
        *,
        prompt: str,
        schema: type[TModel],
        model: str,
        system_instruction: str | None = None,
        temperature: float = 0.0,
    ) -> StructuredResult:
        from google.genai import types

        requested = model
        model = self.resolve_model(requested)
        usage = Usage(model=model)
        if model != requested:
            usage.fallback = f"{requested} -> {model}"

        def build_config() -> Any:
            return types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                temperature=temperature,
                system_instruction=system_instruction,
            )

        def call(contents: str) -> Any:
            usage.throttled_s += self.limiter.acquire(model)
            return self.client.models.generate_content(
                model=model, contents=contents, config=build_config()
            )

        def call_with_fallback(contents: str) -> Any:
            nonlocal model
            while True:
                try:
                    return retry_call(
                        lambda: call(contents),
                        max_attempts=self.settings.llm_max_attempts,
                        base=self.settings.llm_backoff_base,
                        max_sleep=self.settings.llm_max_sleep,
                        label=f"generate[{model}]",
                    )
                except Exception as exc:
                    if not is_daily_quota(exc):
                        raise
                    mark_exhausted(model)
                    nxt = self.resolve_model(model)
                    if nxt == model:
                        raise
                    logger.warning(
                        "%s: daily quota exhausted, falling back to %s", model, nxt
                    )
                    model = nxt
                    usage.model = nxt
                    usage.fallback = f"{requested} -> {nxt}"

        raw_text = ""
        current = prompt
        # attempt 0 = original ask, attempt 1 = self-correction with the error
        for attempt in range(2):
            response = call_with_fallback(current)
            usage.calls += 1
            self._tally(usage, response)

            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, schema):
                usage.retries = attempt
                return StructuredResult(data=parsed, usage=usage)

            raw_text = (getattr(response, "text", None) or "").strip()
            try:
                return StructuredResult(
                    data=schema.model_validate(json.loads(raw_text)), usage=usage
                )
            except (ValidationError, json.JSONDecodeError) as exc:
                if attempt == 1:
                    raise LLMError(
                        f"{model} returned invalid output twice: {exc}"
                    ) from exc
                logger.warning("%s: invalid output, self-correcting", model)
                usage.retries += 1
                current = (
                    prompt
                    + "\n\n"
                    + REPAIR_TEMPLATE.format(
                        errors=str(exc)[:2000], previous=raw_text[:4000]
                    )
                )

        raise LLMError(f"{model} produced no valid output")

    @staticmethod
    def _tally(usage: Usage, response: Any) -> None:
        meta = getattr(response, "usage_metadata", None)
        if meta is None:
            return
        usage.prompt_tokens += getattr(meta, "prompt_token_count", 0) or 0
        usage.output_tokens += getattr(meta, "candidates_token_count", 0) or 0

    # -- embeddings --------------------------------------------------------

    def embed(
        self, texts: Sequence[str], *, model: str | None = None
    ) -> list[list[float]]:
        """Embed each text separately, returning exactly one vector per input.

        Note the ``types.Content`` wrapping. A plain ``list[str]`` is read by
        the API as *parts of a single input*, and comes back as ONE vector for
        the concatenation -- silently, with no error. That would misalign every
        claim vector in the aligner while still looking like it worked, so the
        length check below is deliberate: this fails loudly or not at all.
        """
        from google.genai import types

        if not texts:
            return []
        model = self.resolve_model(model or self.settings.embedding_model)
        while True:
            try:
                vectors = self._embed_with(model, texts)
                self.last_embed_model = model
                return vectors
            except Exception as exc:
                if not is_daily_quota(exc):
                    raise
                mark_exhausted(model)
                nxt = self.resolve_model(model)
                if nxt == model:
                    raise
                # Start over: vectors from two models cannot be compared.
                logger.warning("%s: daily quota exhausted, embedding with %s", model, nxt)
                model = nxt

    def _embed_with(self, model: str, texts: Sequence[str]) -> list[list[float]]:
        from google.genai import types

        vectors: list[list[float]] = []
        for chunk in _chunks(list(texts), self.EMBED_BATCH):
            contents = [
                types.Content(parts=[types.Part(text=t or " ")]) for t in chunk
            ]

            def call(contents: Any = contents) -> Any:
                self.limiter.acquire(model, cost=len(contents))
                return self.client.models.embed_content(
                    model=model,
                    contents=contents,
                    config=types.EmbedContentConfig(
                        output_dimensionality=self.settings.embedding_dim
                    ),
                )

            response = retry_call(
                call,
                max_attempts=self.settings.llm_max_attempts,
                base=self.settings.llm_backoff_base,
                max_sleep=self.settings.llm_max_sleep,
                label=f"embed[{model}]",
            )
            embeddings = list(response.embeddings or [])
            if len(embeddings) != len(chunk):
                raise LLMError(
                    f"{model} returned {len(embeddings)} embeddings for "
                    f"{len(chunk)} inputs. Claim vectors would be misaligned; "
                    "refusing to continue."
                )
            vectors.extend(list(e.values) for e in embeddings)

        return vectors


def _chunks(items: list[Any], size: int) -> list[list[Any]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def get_provider(settings: Settings | None = None) -> LLMProvider:
    return GeminiProvider(settings)
