"""Background execution for analyses.

A bounded thread pool rather than FastAPI's BackgroundTasks: an analysis is
minutes of rate-limited model calls, and the pool size is what keeps many
uploads from multiplying quota pressure. Tests swap in ``InlineRunner``.
"""

from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable

logger = logging.getLogger("clashmap.jobs")


class JobRunner:
    def __init__(self, max_workers: int = 2) -> None:
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, max_workers), thread_name_prefix="analysis"
        )

    def submit(self, fn: Callable[..., Any], *args: Any) -> None:
        future = self._pool.submit(fn, *args)
        future.add_done_callback(_log_failure)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class InlineRunner:
    """Runs the job immediately, in the caller's thread. For tests."""

    def submit(self, fn: Callable[..., Any], *args: Any) -> None:
        fn(*args)

    def shutdown(self) -> None:
        pass


def _log_failure(future: Future) -> None:
    exc = future.exception()
    if exc is not None:
        logger.error("analysis job crashed", exc_info=exc)
