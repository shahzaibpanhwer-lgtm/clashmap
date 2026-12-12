"""Retry helpers for flaky LLM transport.

Two distinct failure modes, deliberately handled separately:

* **Transport failures** (429 rate limit, 5xx, timeouts) -- retry the identical
  request with exponential backoff and jitter.
* **Schema-validation failures** -- the model answered, but the answer did not
  fit the Pydantic schema. Retrying identically is pointless; the provider
  instead feeds the validation error back into the prompt. That lives in
  ``provider.py`` and is counted as a *self-correction* in the trace.
"""

from __future__ import annotations

import logging
import random
import re
import time
from typing import Callable, TypeVar

logger = logging.getLogger("clashmap.llm.retry")

T = TypeVar("T")

# HTTP codes worth retrying: rate limited, or a transient server problem.
RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}


_RETRY_DELAY = (
    re.compile(r"retryDelay['\"]?\s*:\s*['\"]?([\d.]+)s"),
    re.compile(r"retry in ([\d.]+)\s*s", re.IGNORECASE),
)


def server_retry_delay(exc: BaseException) -> float | None:
    """The wait the server asked for, if it said (Gemini 429s usually do)."""
    text = str(exc)
    for pattern in _RETRY_DELAY:
        match = pattern.search(text)
        if match:
            return float(match.group(1))
    return None


def is_daily_quota(exc: BaseException) -> bool:
    """A per-day quota will not recover by waiting a minute: fail fast."""
    text = str(exc).lower()
    return "per day" in text and "per minute" not in text


def describe_failure(exc: BaseException) -> str:
    """A short, plain cause for a failed model call, for warnings a user reads."""
    text = str(exc)
    low = text.lower()
    if is_daily_quota(exc):
        return "the model's free daily quota is used up"
    if "api key not valid" in low or "api_key_invalid" in low or "api key expired" in low:
        return "the API key was rejected as invalid; copy it again from AI Studio"
    if "not found" in low or " 404" in text or text.startswith("404"):
        return "the model name in .env is not available to this key"
    if "permission" in low or " 403" in text or text.startswith("403"):
        return "the key's project is not allowed to use this model"
    if "per minute" in low or "429" in text:
        return "the model's per-minute rate limit was hit"
    if "503" in text or "unavailable" in low or "overloaded" in low:
        return "the model was busy (503)"
    return "the model was unavailable"


def is_retryable(exc: BaseException) -> bool:
    """True if ``exc`` looks transient rather than a bug in our request."""
    if is_daily_quota(exc):
        return False
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code in RETRYABLE_STATUS
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    text = f"{type(exc).__name__} {exc}".lower()
    markers = (
        "deadline",
        "timeout",
        "unavailable",
        "overloaded",
        "rate limit",
        "resource_exhausted",
        "too many requests",
        "connection reset",
        "temporarily",
    )
    return any(m in text for m in markers)


def retry_call(
    fn: Callable[[], T],
    *,
    max_attempts: int = 4,
    base: float = 1.5,
    max_sleep: float = 90.0,
    label: str = "llm",
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call ``fn``, retrying transient failures with exponential backoff.

    Non-retryable errors (bad request, auth, not-found) are raised immediately
    so a typo in a model name fails loudly instead of burning the quota.
    """
    last: BaseException | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            last = exc
            if not is_retryable(exc) or attempt == max_attempts:
                raise
            asked = server_retry_delay(exc)
            if asked is not None:
                # The server knows when quota frees up; guessing shorter just
                # burns another attempt.
                delay = min(asked + 1.0 + random.random(), max_sleep)
            else:
                delay = min(base ** attempt, max_sleep)
                delay *= 0.5 + random.random()  # jitter: avoid thundering herd
            logger.warning(
                "%s attempt %d/%d failed (%s); retrying in %.1fs",
                label,
                attempt,
                max_attempts,
                type(exc).__name__,
                delay,
            )
            sleep(delay)
    assert last is not None
    raise last
