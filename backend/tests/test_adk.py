"""ClashMap on Google ADK: the same stages, run by an ADK SequentialAgent."""

import asyncio

import pytest

pytest.importorskip("google.adk")

from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

from backend.adk.agents import DOCUMENTS, RESULT, build_root_agent  # noqa: E402
from backend.models.schemas import AnalysisResult  # noqa: E402
from backend.tests.test_orchestrator import doc, pipeline  # noqa: E402


async def run_in_adk(state, message="analyse"):
    pipe, _ = pipeline()
    runner = InMemoryRunner(agent=build_root_agent(lambda: pipe), app_name="clashmap")
    session = await runner.session_service.create_session(
        app_name="clashmap", user_id="analyst", state=state
    )
    events = [
        e async for e in runner.run_async(
            user_id="analyst", session_id=session.id,
            new_message=types.Content(role="user", parts=[types.Part(text=message)]),
        )
    ]
    final = await runner.session_service.get_session(
        app_name="clashmap", user_id="analyst", session_id=session.id
    )
    return events, final.state


def test_the_adk_tree_mirrors_the_pipeline():
    root = build_root_agent()
    assert root.name == "clashmap"
    assert [a.name for a in root.sub_agents] == [
        "ingest", "extractor", "aligner", "judge", "verifier", "reporter"]


def test_a_full_run_through_adk_matches_the_service():
    documents = [doc("a").model_dump(mode="json"), doc("b").model_dump(mode="json")]
    events, state = asyncio.run(run_in_adk({DOCUMENTS: documents}))

    stage_events = [e for e in events if e.author != "user" and e.content]
    assert [e.author for e in stage_events] == [
        "ingest", "extractor", "aligner", "judge", "verifier", "reporter"]
    assert stage_events[4].content.parts[0].text == "verifier: 1 confirmed"

    result = AnalysisResult.model_validate(state[RESULT])
    assert result.status == "COMPLETE" and result.executive_summary
    assert [s.agent.value for s in result.trace] == [
        "ingest", "extractor", "aligner", "judge", "verifier", "reporter"]
    assert [s.step_index for s in result.trace] == list(range(6))
    assert [f.verifier_status for f in result.findings] == ["CONFIRMED"]

    # The service's own pipeline gives the same findings for the same input.
    pipe, _ = pipeline()
    direct = pipe.run([doc("a"), doc("b")])
    assert [(f.subject, f.verifier_status) for f in direct.findings] == [
        (f.subject, f.verifier_status) for f in result.findings]


def test_without_documents_it_asks_for_a_sample_topic():
    with pytest.raises(ValueError, match="sample topic"):
        asyncio.run(run_in_adk({}, message="hello"))
