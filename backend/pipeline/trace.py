"""Pipeline tracing.

Every agent runs inside a ``Tracer.step(...)`` context. The resulting list of
``TraceStep`` is what the UI animates, and what shows judges that this is a
multi-step agent pipeline rather than one prompt: per-agent counts, model used,
token spend, retries (self-correction) and timings.

The tracer is mutated live, so a polling ``GET /analyses/{id}/trace`` sees
progress while the run is still going.
"""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from backend.models.schemas import AgentName, TraceStep

logger = logging.getLogger("clashmap.trace")


class StepHandle:
    """Handle given to an agent so it can report what it did."""

    def __init__(self, step: TraceStep, lock: threading.Lock) -> None:
        self._step = step
        self._lock = lock

    @property
    def step(self) -> TraceStep:
        return self._step

    def set_inputs(self, n: int) -> None:
        with self._lock:
            self._step.inputs_count = n

    def set_outputs(self, n: int) -> None:
        with self._lock:
            self._step.outputs_count = n

    def set_model(self, model: str) -> None:
        with self._lock:
            self._step.model = model

    def note(self, message: str) -> None:
        with self._lock:
            self._step.message = message

    def detail(self, **kwargs: int | str | float) -> None:
        with self._lock:
            self._step.detail.update(kwargs)

    def snapshot_detail(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._step.detail)

    def increment(self, key: str, by: int = 1) -> None:
        """Atomically add to a counter in ``detail``; agents fan out across threads."""
        with self._lock:
            current = self._step.detail.get(key, 0)
            self._step.detail[key] = int(current) + by

    def record_usage(self, usage: Any) -> None:
        """Record a provider ``Usage``, including any model fallback it took."""
        self.record_llm_call(
            prompt_tokens=usage.prompt_tokens,
            output_tokens=usage.output_tokens,
            retries=usage.retries,
            throttled_s=usage.throttled_s,
        )
        fallback = getattr(usage, "fallback", None)
        if fallback:
            with self._lock:
                self._step.detail["model_fallback"] = fallback
                self._step.model = getattr(usage, "model", None) or self._step.model

    def record_llm_call(
        self,
        *,
        prompt_tokens: int | None = None,
        output_tokens: int | None = None,
        retries: int = 0,
        throttled_s: float = 0.0,
    ) -> None:
        """Accumulate usage from one LLM call (thread-safe: agents fan out)."""
        with self._lock:
            self._step.llm_calls += 1
            self._step.retries += retries
            if throttled_s > 0:
                waited = int(self._step.detail.get("quota_wait_s", 0))
                self._step.detail["quota_wait_s"] = waited + round(throttled_s)
            if prompt_tokens:
                self._step.prompt_tokens = (self._step.prompt_tokens or 0) + prompt_tokens
            if output_tokens:
                self._step.output_tokens = (self._step.output_tokens or 0) + output_tokens


class Tracer:
    """Collects ``TraceStep``s for one analysis run."""

    def __init__(self, on_change: Callable[[], None] | None = None) -> None:
        self._steps: list[TraceStep] = []
        self._lock = threading.Lock()
        #: Called (outside the lock) when a step starts and when it ends, so a
        #: watcher sees "verifier: running" rather than only finished stages.
        self.on_change = on_change

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:  # noqa: BLE001 - a watcher must not break a run
                logger.exception("trace on_change hook failed")

    @classmethod
    def resume(cls, steps: list[TraceStep]) -> "Tracer":
        """Continue a trace recorded earlier, e.g. by the previous ADK stage."""
        tracer = cls()
        tracer._steps = [s.model_copy(deep=True) for s in steps]
        return tracer

    @property
    def steps(self) -> list[TraceStep]:
        with self._lock:
            return list(self._steps)

    def snapshot(self) -> list[TraceStep]:
        """Deep-ish copy safe to serialize while the run is in flight."""
        with self._lock:
            return [s.model_copy(deep=True) for s in self._steps]

    @contextmanager
    def step(self, agent: AgentName, *, message: str = "") -> Iterator[StepHandle]:
        with self._lock:
            step = TraceStep(
                step_index=len(self._steps), agent=agent, message=message
            )
            self._steps.append(step)
        handle = StepHandle(step, self._lock)
        started = time.perf_counter()
        logger.info("[%s] start", agent.value)
        self._changed()
        try:
            yield handle
        except Exception as exc:  # noqa: BLE001 - recorded then re-raised
            with self._lock:
                step.status = "FAILED"
                step.error = f"{type(exc).__name__}: {exc}"
                step.finished_at = datetime.now(timezone.utc)
                step.duration_ms = int((time.perf_counter() - started) * 1000)
            logger.exception("[%s] failed", agent.value)
            raise
        else:
            with self._lock:
                step.status = "OK"
                step.finished_at = datetime.now(timezone.utc)
                step.duration_ms = int((time.perf_counter() - started) * 1000)
            logger.info(
                "[%s] ok in %sms (in=%d out=%d llm=%d retries=%d)",
                agent.value,
                step.duration_ms,
                step.inputs_count,
                step.outputs_count,
                step.llm_calls,
                step.retries,
            )
