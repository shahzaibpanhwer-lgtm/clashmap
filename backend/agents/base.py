"""Shared agent contract.

Every agent is a class with one public method, ``run``, taking a typed input
and a ``RunContext``. Keeping this uniform is what lets the five agents be
written by different people in parallel and tested in isolation.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Generic, TypeVar

from backend.config import Settings, get_settings
from backend.llm.provider import LLMProvider
from backend.pipeline.trace import StepHandle

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"

TIn = TypeVar("TIn")
TOut = TypeVar("TOut")


@lru_cache(maxsize=64)
def load_prompt(name: str) -> str:
    """Load a versioned prompt template, e.g. ``load_prompt('judge.v1')``.

    Prompts live in ``agents/prompts/*.md`` so they can be tuned and diffed
    without touching Python.
    """
    path = PROMPT_DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"prompt template not found: {path}")
    return path.read_text(encoding="utf-8")


@dataclass
class RunContext:
    """Everything an agent needs that is not its own input."""

    provider: LLMProvider
    settings: Settings
    step: StepHandle

    @classmethod
    def build(
        cls, provider: LLMProvider, step: StepHandle, settings: Settings | None = None
    ) -> "RunContext":
        return cls(provider=provider, settings=settings or get_settings(), step=step)


class Agent(ABC, Generic[TIn, TOut]):
    """Base class for all pipeline agents."""

    name: str = "agent"
    #: Which ``Settings`` attribute holds this agent's model name.
    model_setting: str = "extractor_model"

    def model_for(self, ctx: RunContext) -> str:
        return getattr(ctx.settings, self.model_setting)

    @abstractmethod
    def run(self, data: TIn, ctx: RunContext) -> TOut:
        """Do this agent's work. Implementations should report into
        ``ctx.step`` so progress is visible in the UI."""
