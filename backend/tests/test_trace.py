"""Tests for the pipeline trace that drives the live UI."""

import pytest

from backend.models.schemas import AgentName
from backend.pipeline.trace import Tracer


def test_step_records_counts_and_timing():
    tracer = Tracer()
    with tracer.step(AgentName.EXTRACTOR, message="extracting") as step:
        step.set_inputs(3)
        step.set_outputs(42)
        step.set_model("gemini-3.8-flash")

    (recorded,) = tracer.snapshot()
    assert recorded.status == "OK"
    assert (recorded.inputs_count, recorded.outputs_count) == (3, 42)
    assert recorded.model == "gemini-3.8-flash"
    assert recorded.duration_ms is not None and recorded.duration_ms >= 0
    assert recorded.finished_at is not None


def test_llm_usage_accumulates_across_calls():
    tracer = Tracer()
    with tracer.step(AgentName.JUDGE) as step:
        step.record_llm_call(prompt_tokens=100, output_tokens=20)
        step.record_llm_call(prompt_tokens=50, output_tokens=10, retries=1)

    (recorded,) = tracer.snapshot()
    assert recorded.llm_calls == 2
    assert recorded.prompt_tokens == 150
    assert recorded.output_tokens == 30
    assert recorded.retries == 1


def test_failure_is_recorded_then_reraised():
    tracer = Tracer()
    with pytest.raises(ValueError, match="boom"):
        with tracer.step(AgentName.VERIFIER):
            raise ValueError("boom")

    (recorded,) = tracer.snapshot()
    assert recorded.status == "FAILED"
    assert "ValueError: boom" in recorded.error
    assert recorded.duration_ms is not None


def test_steps_are_indexed_in_order():
    tracer = Tracer()
    for agent in (AgentName.INGEST, AgentName.EXTRACTOR, AgentName.REPORTER):
        with tracer.step(agent):
            pass
    steps = tracer.snapshot()
    assert [s.step_index for s in steps] == [0, 1, 2]
    assert [s.agent for s in steps] == [
        AgentName.INGEST,
        AgentName.EXTRACTOR,
        AgentName.REPORTER,
    ]


def test_snapshot_is_detached_from_live_steps():
    """Polling must not hand out objects that mutate underneath the caller."""
    tracer = Tracer()
    with tracer.step(AgentName.ALIGNER) as step:
        step.set_outputs(1)
        snapshot = tracer.snapshot()
        step.set_outputs(99)
    assert snapshot[0].outputs_count == 1
    assert tracer.snapshot()[0].outputs_count == 99


def test_detail_dict_is_merged():
    tracer = Tracer()
    with tracer.step(AgentName.ALIGNER) as step:
        step.detail(pairs_considered=120)
        step.detail(pairs_kept=14)
    assert tracer.snapshot()[0].detail == {
        "pairs_considered": 120,
        "pairs_kept": 14,
    }


def test_increment_is_atomic_across_threads():
    import threading

    tracer = Tracer()
    with tracer.step(AgentName.VERIFIER) as step:
        threads = [
            threading.Thread(target=lambda: [step.increment("n") for _ in range(500)])
            for _ in range(8)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert tracer.snapshot()[0].detail["n"] == 4000


def test_record_usage_surfaces_a_model_fallback():
    from backend.llm.provider import Usage

    tracer = Tracer()
    with tracer.step(AgentName.VERIFIER) as step:
        step.set_model("strong")
        step.record_usage(Usage(prompt_tokens=7, output_tokens=3, model="strong"))
        step.record_usage(
            Usage(prompt_tokens=5, output_tokens=2, model="fast", fallback="strong -> fast")
        )
    recorded = tracer.snapshot()[0]
    assert recorded.llm_calls == 2
    assert recorded.prompt_tokens == 12
    assert recorded.model == "fast"
    assert recorded.detail["model_fallback"] == "strong -> fast"
