"""Offline stand-ins for the LLM provider.

Agents are written against ``LLMProvider``, so they can be exercised end to end
here with scripted responses: no key, no quota, no flakiness. Live behaviour is
covered separately by ``scripts/smoke.py`` and ``eval``.
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

from pydantic import BaseModel

from backend.config import Settings
from backend.llm.provider import LLMProvider, StructuredResult, Usage
from backend.models.schemas import AgentName
from backend.pipeline.trace import StepHandle, Tracer

Handler = Callable[[str], BaseModel]


class FakeProvider(LLMProvider):
    """Scripted provider.

    ``handlers`` maps a response schema to a function of the prompt, so a test
    states *what the model says for this kind of call* without caring how many
    calls the agent makes. ``embedder`` maps text to a vector.
    """

    def __init__(
        self,
        handlers: dict[type[BaseModel], Handler] | None = None,
        embedder: Callable[[str], list[float]] | None = None,
    ) -> None:
        self.handlers = handlers or {}
        self.embedder = embedder or (lambda _: [1.0, 0.0, 0.0])
        self.prompts: list[tuple[type[BaseModel], str]] = []
        self.embedded: list[str] = []

    def generate_structured(
        self,
        *,
        prompt: str,
        schema: type[BaseModel],
        model: str,
        system_instruction: str | None = None,
        temperature: float = 0.0,
    ) -> StructuredResult:
        self.prompts.append((schema, prompt))
        if schema not in self.handlers:
            raise AssertionError(f"FakeProvider has no handler for {schema.__name__}")
        return StructuredResult(
            data=self.handlers[schema](prompt),
            usage=Usage(prompt_tokens=10, output_tokens=5, calls=1),
        )

    def embed(self, texts: Sequence[str], *, model: str | None = None) -> list[list[float]]:
        self.embedded.extend(texts)
        return [self.embedder(t) for t in texts]

    def calls_for(self, schema: type[BaseModel]) -> list[str]:
        return [p for s, p in self.prompts if s is schema]


def make_step(agent: AgentName = AgentName.EXTRACTOR) -> tuple[Tracer, StepHandle, Any]:
    """A live tracer step for tests; close it with ``ctx_manager.__exit__``."""
    tracer = Tracer()
    manager = tracer.step(agent)
    handle = manager.__enter__()
    return tracer, handle, manager


def make_settings(**overrides: Any) -> Settings:
    """Settings isolated from any developer .env file."""
    base = dict(
        GEMINI_API_KEY="test",
        ALIGN_SIMILARITY_THRESHOLD=0.82,
        ALIGN_TOP_K=4,
    )
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]
