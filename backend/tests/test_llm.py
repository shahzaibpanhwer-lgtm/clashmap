"""Tests for transport retry and schema self-correction.

Both run entirely offline against a fake client, so the resilience behaviour is
verified without spending quota -- and stays verified on a laptop with no key.
"""

import pytest
from pydantic import BaseModel

from backend.config import Settings
from backend.llm.provider import (
    GeminiProvider,
    LLMError,
    mark_exhausted,
    parse_fallbacks,
)
from backend.llm.retry import is_retryable, retry_call
from backend.tests.fakes import make_settings


class Answer(BaseModel):
    subject: str
    confidence: float


# -- retry_call ------------------------------------------------------------


class Boom(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"http {code}")
        self.code = code


def test_retry_call_returns_first_success():
    calls = []
    assert retry_call(lambda: (calls.append(1), "ok")[1], sleep=lambda _: None) == "ok"
    assert len(calls) == 1


def test_retry_call_retries_then_succeeds():
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise Boom(429)
        return "ok"

    assert retry_call(flaky, sleep=lambda _: None) == "ok"
    assert attempts["n"] == 3


def test_retry_call_gives_up_after_max_attempts():
    with pytest.raises(Boom):
        retry_call(lambda: (_ for _ in ()).throw(Boom(503)), max_attempts=2, sleep=lambda _: None)


def test_retry_call_does_not_retry_client_errors():
    """A bad model name must fail loudly, not burn four attempts of quota."""
    attempts = {"n": 0}

    def bad_request():
        attempts["n"] += 1
        raise Boom(404)

    with pytest.raises(Boom):
        retry_call(bad_request, sleep=lambda _: None)
    assert attempts["n"] == 1


def test_retry_call_sleeps_with_growing_backoff():
    slept: list[float] = []
    with pytest.raises(Boom):
        retry_call(
            lambda: (_ for _ in ()).throw(Boom(500)),
            max_attempts=4,
            base=2.0,
            sleep=slept.append,
        )
    assert len(slept) == 3
    assert slept[0] < slept[-1]  # jittered, but trending up


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (Boom(429), True),
        (Boom(503), True),
        (Boom(400), False),
        (Boom(401), False),
        (TimeoutError("slow"), True),
        (RuntimeError("model is overloaded"), True),
        (RuntimeError("invalid argument"), False),
    ],
)
def test_is_retryable(exc, expected):
    assert is_retryable(exc) is expected


# -- structured generation + self-correction -------------------------------


class FakeResponse:
    def __init__(self, *, parsed=None, text=None, prompt_tokens=10, output_tokens=5):
        self.parsed = parsed
        self.text = text
        self.usage_metadata = type(
            "U",
            (),
            {
                "prompt_token_count": prompt_tokens,
                "candidates_token_count": output_tokens,
            },
        )()


class FakeModels:
    def __init__(self, responses):
        self._responses = list(responses)
        self.prompts: list[str] = []
        self.models_used: list[str] = []

    def generate_content(self, *, model, contents, config):
        self.prompts.append(contents)
        self.models_used.append(model)
        result = self._responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FakeClient:
    def __init__(self, responses):
        self.models = FakeModels(responses)


def build_provider(responses) -> tuple[GeminiProvider, FakeClient]:
    # Near-zero backoff: the sleep behaviour is covered by the retry_call
    # tests above, and real sleeps have no place in a unit suite.
    provider = GeminiProvider(
        Settings(GEMINI_API_KEY="test", LLM_BACKOFF_BASE=0.001)
    )
    client = FakeClient(responses)
    provider._client = client
    return provider, client


def test_generate_structured_returns_parsed_object():
    answer = Answer(subject="gold", confidence=0.9)
    provider, client = build_provider([FakeResponse(parsed=answer)])

    result = provider.generate_structured(
        prompt="p", schema=Answer, model="fake-model"
    )

    assert result.data is answer
    assert result.usage.calls == 1
    assert result.usage.retries == 0
    assert result.usage.prompt_tokens == 10
    assert len(client.models.prompts) == 1


def test_generate_structured_falls_back_to_raw_json():
    """Some responses arrive unparsed; valid JSON in .text is still fine."""
    provider, _ = build_provider(
        [FakeResponse(text='{"subject": "gold", "confidence": 0.5}')]
    )
    result = provider.generate_structured(
        prompt="p", schema=Answer, model="fake-model"
    )
    assert result.data.subject == "gold"
    assert result.usage.retries == 0


def test_generate_structured_self_corrects_once():
    """The headline behaviour: a bad response is re-asked with the error."""
    provider, client = build_provider(
        [
            FakeResponse(text='{"subject": "gold"}'),  # missing confidence
            FakeResponse(parsed=Answer(subject="gold", confidence=0.7)),
        ]
    )

    result = provider.generate_structured(
        prompt="original prompt", schema=Answer, model="fake-model"
    )

    assert result.data.confidence == 0.7
    assert result.usage.calls == 2
    assert result.usage.retries == 1

    repair = client.models.prompts[1]
    assert "original prompt" in repair
    assert "did not satisfy the required JSON schema" in repair
    assert "confidence" in repair  # the validation error was fed back
    assert '{"subject": "gold"}' in repair  # and so was the bad output


def test_generate_structured_gives_up_after_second_failure():
    provider, client = build_provider(
        [FakeResponse(text="not json at all"), FakeResponse(text="still not json")]
    )
    with pytest.raises(LLMError, match="invalid output twice"):
        provider.generate_structured(prompt="p", schema=Answer, model="fake-model")
    assert len(client.models.prompts) == 2


def test_generate_structured_retries_transport_errors_transparently():
    provider, client = build_provider(
        [Boom(503), FakeResponse(parsed=Answer(subject="gold", confidence=0.1))]
    )
    result = provider.generate_structured(
        prompt="p", schema=Answer, model="fake-model"
    )
    assert result.data.subject == "gold"
    # A transport retry is not a self-correction: it must not inflate the count.
    assert result.usage.retries == 0


def test_embed_wraps_each_text_in_its_own_content():
    """Regression: a plain list[str] is read by the API as parts of ONE input.

    It then returns a single vector for the concatenation, with no error, which
    would misalign every claim vector in the aligner. Each text must be wrapped
    in its own Content.
    """
    captured = {}

    class EmbedModels:
        def embed_content(self, *, model, contents, config):
            captured["contents"] = contents
            return type(
                "R",
                (),
                {"embeddings": [type("E", (), {"values": [0.1, 0.2]})() for _ in contents]},
            )()

    provider = GeminiProvider(Settings(GEMINI_API_KEY="test"))
    provider._client = type("C", (), {"models": EmbedModels()})()

    assert provider.embed(["a", "b"]) == [[0.1, 0.2], [0.1, 0.2]]

    contents = captured["contents"]
    assert len(contents) == 2, "each text needs its own Content"
    assert not isinstance(contents[0], str), "bare strings get concatenated"
    assert [c.parts[0].text for c in contents] == ["a", "b"]


def test_embed_raises_when_vector_count_does_not_match_inputs():
    """A silent length mismatch would corrupt every alignment downstream."""

    class ShortModels:
        def embed_content(self, *, model, contents, config):
            return type(
                "R", (), {"embeddings": [type("E", (), {"values": [0.1]})()]}
            )()

    provider = GeminiProvider(Settings(GEMINI_API_KEY="test"))
    provider._client = type("C", (), {"models": ShortModels()})()

    with pytest.raises(LLMError, match="misaligned"):
        provider.embed(["a", "b", "c"])


def test_embed_batches_large_inputs():
    calls = []

    class BatchModels:
        def embed_content(self, *, model, contents, config):
            calls.append(len(contents))
            return type(
                "R",
                (),
                {"embeddings": [type("E", (), {"values": [0.0]})() for _ in contents]},
            )()

    from backend.llm.ratelimit import RateLimiter

    provider = GeminiProvider(
        Settings(GEMINI_API_KEY="test"), limiter=RateLimiter({"gemini-embedding-2": 10_000})
    )
    provider._client = type("C", (), {"models": BatchModels()})()

    vectors = provider.embed([f"t{i}" for i in range(150)])
    assert len(vectors) == 150
    assert calls == [64, 64, 22]


def test_embed_short_circuits_on_empty_input():
    provider = GeminiProvider(Settings(GEMINI_API_KEY="test"))
    assert provider.embed([]) == []  # no client needed


def test_client_is_built_once_under_concurrent_first_use(monkeypatch):
    """Regression: racing threads each built a client; the orphan's cleanup
    closed the connection the survivor was using mid-request."""
    import threading
    import time

    from google import genai

    built = []

    class SlowClient:
        def __init__(self, api_key):
            time.sleep(0.05)  # widen the race window
            built.append(self)

    monkeypatch.setattr(genai, "Client", SlowClient)
    provider = GeminiProvider(Settings(GEMINI_API_KEY="test"))

    seen = []
    barrier = threading.Barrier(8)

    def grab():
        barrier.wait()
        seen.append(provider.client)

    threads = [threading.Thread(target=grab) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(built) == 1
    assert all(c is built[0] for c in seen)


# -- daily-quota fallback ----------------------------------------------------


class DailyQuota(Exception):
    """Shaped like the free-tier 429 that waiting cannot fix."""

    code = 429

    def __init__(self) -> None:
        super().__init__(
            "429 RESOURCE_EXHAUSTED. Quota exceeded for metric: "
            "generate_content_free_tier_requests, limit: 20, model: strong, "
            "description: Generate content requests per day limit exceeded"
        )


def fallback_provider(responses, chain="strong>fast"):
    provider = GeminiProvider(
        Settings(
            _env_file=None,
            GEMINI_API_KEY="test",
            LLM_BACKOFF_BASE=0.001,
            MODEL_FALLBACKS=chain,
        )
    )
    client = FakeClient(responses)
    provider._client = client
    return provider, client


def test_parse_fallbacks():
    assert parse_fallbacks("a>b, b > c,,bad,x>x") == {"a": "b", "b": "c"}
    assert parse_fallbacks("") == {}


def test_daily_quota_falls_back_once_and_remembers():
    ok = Answer(subject="gold", confidence=0.4)
    provider, client = fallback_provider(
        [DailyQuota(), FakeResponse(parsed=ok), FakeResponse(parsed=ok)]
    )

    first = provider.generate_structured(prompt="p", schema=Answer, model="strong")
    second = provider.generate_structured(prompt="p", schema=Answer, model="strong")

    # Exhausted after ONE try (no retrying a daily quota), then never asked again.
    assert client.models.models_used == ["strong", "fast", "fast"]
    assert first.usage.model == "fast"
    assert first.usage.fallback == "strong -> fast"
    assert second.usage.fallback == "strong -> fast"


def test_daily_quota_without_fallback_raises():
    provider, client = fallback_provider([DailyQuota()], chain="")
    with pytest.raises(DailyQuota):
        provider.generate_structured(prompt="p", schema=Answer, model="strong")
    assert client.models.models_used == ["strong"]


def test_fallback_chain_ends_when_every_model_is_exhausted():
    provider, client = fallback_provider([DailyQuota(), DailyQuota()])
    with pytest.raises(DailyQuota):
        provider.generate_structured(prompt="p", schema=Answer, model="strong")
    assert client.models.models_used == ["strong", "fast"]


def test_resolve_model_survives_a_cycle():
    provider, _ = fallback_provider([], chain="a>b,b>a")
    mark_exhausted("a")
    mark_exhausted("b")
    assert provider.resolve_model("a") in {"a", "b"}


def test_no_fallback_recorded_on_a_healthy_call():
    ok = Answer(subject="gold", confidence=0.4)
    provider, _ = fallback_provider([FakeResponse(parsed=ok)])
    result = provider.generate_structured(prompt="p", schema=Answer, model="strong")
    assert result.usage.model == "strong"
    assert result.usage.fallback is None


def test_exhaustion_expires_so_a_server_retries_after_the_daily_reset():
    from backend.llm.provider import EXHAUSTION_TTL_S, is_exhausted

    mark_exhausted("strong", now=1000.0)
    assert is_exhausted("strong", now=1000.0 + EXHAUSTION_TTL_S - 1)
    assert not is_exhausted("strong", now=1000.0 + EXHAUSTION_TTL_S + 1)
    assert not is_exhausted("strong", now=1000.0 + 1)  # entry was dropped


# -- backend choice: Gemini API key or Vertex AI ------------------------------


def capture_client(monkeypatch) -> list[dict]:
    from google import genai

    calls: list[dict] = []
    monkeypatch.setattr(genai, "Client", lambda **kwargs: calls.append(kwargs) or kwargs)
    return calls


def test_api_key_backend_builds_a_key_client(monkeypatch):
    from backend.llm.provider import make_client

    calls = capture_client(monkeypatch)
    make_client(make_settings(GEMINI_API_KEY=" abc "))
    assert calls == [{"api_key": "abc"}]


def test_vertex_backend_uses_project_credentials_not_a_key(monkeypatch):
    from backend.llm.provider import make_client

    calls = capture_client(monkeypatch)
    settings = make_settings(
        GEMINI_BACKEND="vertex", GEMINI_API_KEY="", GCP_PROJECT_ID="demo-project",
        VERTEX_LOCATION="us-central1",
    )
    make_client(settings)
    assert calls == [{"vertexai": True, "project": "demo-project", "location": "us-central1"}]
    assert settings.llm_ready and not settings.has_api_key


def test_vertex_backend_without_a_project_is_not_ready(monkeypatch):
    from backend.llm.provider import make_client

    calls = capture_client(monkeypatch)
    settings = make_settings(GEMINI_BACKEND="Vertex", GCP_PROJECT_ID="")
    assert not settings.llm_ready
    assert "GCP_PROJECT_ID" in settings.llm_not_ready_reason
    with pytest.raises(RuntimeError, match="GCP_PROJECT_ID"):
        make_client(settings)
    assert calls == []


def test_unknown_backend_is_rejected():
    with pytest.raises(ValueError, match="GEMINI_BACKEND"):
        make_settings(GEMINI_BACKEND="openai").llm_ready


def test_embed_falls_back_to_the_second_model_and_starts_over():
    """A spent daily embedding quota moves every text to the fallback model:
    vectors from two models cannot be compared, so none are kept."""
    from backend.llm.provider import reset_exhausted
    from backend.llm.ratelimit import RateLimiter

    reset_exhausted()
    calls = []

    class Models:
        def embed_content(self, *, model, contents, config):
            calls.append((model, len(contents)))
            if model == "gemini-embedding-2" and len(calls) > 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED Embed content requests per day limit exceeded")
            return type("R", (), {"embeddings": [type("E", (), {"values": [1.0]})() for _ in contents]})()

    provider = GeminiProvider(
        Settings(GEMINI_API_KEY="test", MODEL_FALLBACKS="", LLM_MAX_ATTEMPTS=1),
        limiter=RateLimiter({}, default=10_000),
    )
    provider._client = type("C", (), {"models": Models()})()
    vectors = provider.embed([f"t{i}" for i in range(70)])
    assert len(vectors) == 70
    assert provider.last_embed_model == "gemini-embedding-001"
    assert calls == [("gemini-embedding-2", 64), ("gemini-embedding-2", 6),
                     ("gemini-embedding-001", 64), ("gemini-embedding-001", 6)]
    reset_exhausted()
