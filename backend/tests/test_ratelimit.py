"""Tests for per-model rate limiting and server-directed retry delays."""

import pytest

from backend.llm.ratelimit import RateLimiter, parse_rpm
from backend.llm.retry import is_daily_quota, is_retryable, retry_call, server_retry_delay


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def limiter(limits, default=None):
    clock = FakeClock()
    return RateLimiter(limits, default=default, clock=clock, sleep=clock.sleep), clock


def test_parse_rpm():
    assert parse_rpm("gemini-3.5-flash-lite:15, gemini-3.6-flash:5") == {
        "gemini-3.5-flash-lite": 15,
        "gemini-3.6-flash": 5,
    }
    assert parse_rpm("") == {}


def test_parse_rpm_rejects_garbage():
    with pytest.raises(ValueError, match="MODEL_RPM"):
        parse_rpm("gemini-3.6-flash=5")


def test_calls_within_quota_do_not_wait():
    rl, clock = limiter({"m": 3})
    assert [rl.acquire("m") for _ in range(3)] == [0.0, 0.0, 0.0]
    assert clock.slept == []


def test_call_beyond_quota_waits_for_the_window():
    rl, clock = limiter({"m": 2})
    rl.acquire("m")
    clock.now = 10.0
    rl.acquire("m")
    waited = rl.acquire("m")
    # The first slot frees at t=60; we were at t=10.
    assert waited == pytest.approx(50.25)
    assert clock.now >= 60.0


def test_models_have_independent_quotas():
    rl, clock = limiter({"slow": 1, "fast": 5})
    rl.acquire("slow")
    for _ in range(5):
        assert rl.acquire("fast") == 0.0


def test_unknown_model_uses_default_and_none_means_unlimited():
    rl, _ = limiter({}, default=1)
    rl.acquire("x")
    assert rl.acquire("x") > 0

    free, clock = limiter({}, default=None)
    for _ in range(100):
        free.acquire("x")
    assert clock.slept == []


GEMINI_429 = (
    "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your "
    "current quota ... Quota exceeded for metric: generate_content_free_tier_requests, "
    "limit: 5, model: gemini-3.6-flash, description: Generate content requests per "
    "minute limit exceeded on Free Tier. Please retry in 48.299653786s.', "
    "'details': [{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '48s'}]}}"
)


class QuotaError(Exception):
    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.code = 429


def test_server_retry_delay_is_parsed():
    assert server_retry_delay(QuotaError(GEMINI_429)) == pytest.approx(48.0)
    assert server_retry_delay(QuotaError("Please retry in 12.5s.")) == pytest.approx(12.5)
    assert server_retry_delay(QuotaError("no hint here")) is None


def test_retry_waits_as_long_as_the_server_asks():
    """Regression: a 5s backoff against a 48s quota window wasted every attempt."""
    slept: list[float] = []
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise QuotaError(GEMINI_429)
        return "ok"

    assert retry_call(flaky, sleep=slept.append) == "ok"
    assert slept[0] >= 48.0


def test_daily_quota_is_not_retried():
    """Waiting a minute cannot fix a per-day limit; fail fast instead."""
    daily = QuotaError("Generate content requests per day limit exceeded on Free Tier")
    assert is_daily_quota(daily)
    assert not is_retryable(daily)

    attempts = {"n": 0}

    def exhausted():
        attempts["n"] += 1
        raise daily

    with pytest.raises(QuotaError):
        retry_call(exhausted, sleep=lambda _: None)
    assert attempts["n"] == 1


def test_per_minute_quota_is_retried():
    assert is_retryable(QuotaError(GEMINI_429))


def test_a_batch_uses_one_slot_per_text():
    """The free tier counts each text of an embedding batch as a request."""
    now = [0.0]
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    limiter = RateLimiter({"emb": 100}, clock=lambda: now[0], sleep=sleep)
    assert limiter.acquire("emb", cost=64) == 0.0
    now[0] = 10.0
    waited = limiter.acquire("emb", cost=64)  # 128 > 100: waits for the first batch to age out
    assert waited > 0 and now[0] >= 60.0
