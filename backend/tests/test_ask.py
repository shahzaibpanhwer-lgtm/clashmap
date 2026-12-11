"""Ask the sources: retrieval, grounded citations, the correction loop, the API."""

import pytest
from fastapi.testclient import TestClient

from backend.agents.ask import AnswerDraft, Citation, SourceQA
from backend.app.jobs import InlineRunner
from backend.app.main import create_app
from backend.ingest.parsers import build_document
from backend.models.schemas import AnalysisResult, AnalysisStatus, EvidenceRef, Finding
from backend.pipeline.orchestrator import Pipeline
from backend.storage.local import LocalStore
from backend.tests.fakes import FakeProvider, make_settings

A = build_document(
    "# Aurum outlook\n\n**Aurum Capital Research**\n\nPublished: 2026-01-14\n\n"
    "We forecast gold averaging $3,450/oz in 2027 as rate cuts support demand.\n\n"
    "Mine supply should reach 3,650 tonnes in 2027 on new projects in Ghana.",
    doc_id="gold_a",
)
B = build_document(
    "# Northbridge view\n\n**Northbridge Research**\n\nPublished: 2026-03-03\n\n"
    "Our 2027 average gold price forecast is $2,900/oz given a firmer dollar.\n\n"
    "We model 2027 mine supply at 3,350 tonnes after project delays.",
    doc_id="gold_b",
)
PRICE_A = next(p.paragraph_index for p in A.paragraphs if "$3,450" in p.text)
PRICE_B = next(p.paragraph_index for p in B.paragraphs if "$2,900" in p.text)


def embed(text: str) -> list[float]:
    t = text.lower()
    return [float("price" in t or "$" in t), float("supply" in t or "tonnes" in t), 0.1]


def result() -> AnalysisResult:
    return AnalysisResult(
        analysis_id="ask01", status=AnalysisStatus.COMPLETE,
        documents=[A.meta, B.meta],
        findings=[Finding(
            finding_id="f1", kind="CONTRADICTION", contradiction_type="NUMERIC",
            subject="2027 average gold price", verifier_status="CONFIRMED",
            verifier_reason="$3,450/oz against $2,900/oz for the same year.",
            evidence=[EvidenceRef(claim_id="c1", doc_id="gold_a", quote="$3,450/oz",
                                  paragraph_index=PRICE_A)],
        )],
    )


def good_answer(prompt: str) -> AnswerDraft:
    return AnswerDraft(
        answer="Aurum expects $3,450/oz; Northbridge expects $2,900/oz.",
        sources_disagree=True,
        citations=[
            Citation(doc_id="gold_a", paragraph_index=PRICE_A, quote="gold averaging $3,450/oz in 2027"),
            Citation(doc_id="gold_b", paragraph_index=PRICE_B, quote="forecast is $2,900/oz"),
        ],
    )


def qa(handler, embedder=embed):
    provider = FakeProvider({AnswerDraft: handler}, embedder=embedder)
    return SourceQA(provider, make_settings()), provider


def test_answer_is_grounded_and_sees_the_verifier_ruling():
    asker, provider = qa(good_answer)
    out = asker.ask("What gold price do they expect in 2027?", result(), [A, B])
    assert out.sources_disagree and out.answerable and not out.corrected
    assert [(c.source, c.paragraph_index) for c in out.citations] == [
        ("Aurum Capital Research", PRICE_A), ("Northbridge Research", PRICE_B)]
    prompt = provider.calls_for(AnswerDraft)[0]
    assert "genuinely disagree (confirmed by the verifier)" in prompt
    assert "$2,900/oz" in prompt and out.related_finding_ids == ["f1"]


def test_paragraph_vectors_are_cached_per_analysis():
    asker, provider = qa(good_answer)
    asker.ask("gold price?", result(), [A, B])
    first = len(provider.embedded)
    asker.ask("mine supply?", result(), [A, B])
    assert len(provider.embedded) == first + 1  # only the new question


def test_every_source_is_retrieved_even_when_one_scores_low():
    asker, _ = qa(good_answer, embedder=lambda t: [float("aurum" in t.lower() or "q" == t), 0.0, 0.01])
    excerpts = asker.retrieve("q", "q", [A, B])
    assert {doc for doc, _, _ in excerpts} == {"gold_a", "gold_b"}


def test_a_made_up_quote_triggers_one_correction_then_is_dropped():
    calls = []

    def answer(prompt):
        calls.append(prompt)
        return AnswerDraft(answer="Aurum is bullish.", citations=[
            Citation(doc_id="gold_a", paragraph_index=PRICE_A, quote="gold will hit $5,000"),
            Citation(doc_id="gold_a", paragraph_index=PRICE_A, quote="as rate cuts support demand"),
        ])

    asker, _ = qa(answer)
    out = asker.ask("Is Aurum bullish?", result(), [A, B])
    assert len(calls) == 2 and "## Fix these citations" in calls[1]
    assert '"gold will hit $5,000"' in calls[1]
    assert out.corrected and out.dropped_citations == 1
    assert [c.quote for c in out.citations] == ["as rate cuts support demand"]


def test_a_quote_cited_at_the_wrong_paragraph_is_re_pointed():
    asker, _ = qa(lambda p: AnswerDraft(answer="x", citations=[
        Citation(doc_id="gold_b", paragraph_index=0, quote="3,350 tonnes after project delays")]))
    out = asker.ask("supply?", result(), [A, B])
    assert out.dropped_citations == 0
    assert B.paragraph(out.citations[0].paragraph_index).text.endswith("project delays.")


# -- API -----------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    store = LocalStore(tmp_path)
    store.save_documents("ask01", [A, B])
    store.save_result(result())
    provider = FakeProvider({AnswerDraft: good_answer}, embedder=embed)
    settings = make_settings(LOCAL_STORAGE_DIR=str(tmp_path))
    app = create_app(settings, store=store, runner=InlineRunner(),
                     pipeline_factory=lambda: Pipeline(provider=provider, settings=settings),
                     recordings_dir=tmp_path / "recordings")
    with TestClient(app) as c:
        yield c


def test_ask_endpoint_answers_with_citations(client):
    r = client.post("/api/analyses/ask01/ask", json={"question": "What price in 2027?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sources_disagree"] is True and len(body["citations"]) == 2
    assert body["citations"][0]["source"] == "Aurum Capital Research"


def test_ask_endpoint_validates_and_finds(client):
    assert client.post("/api/analyses/ask01/ask", json={"question": "?"}).status_code == 422
    assert client.post("/api/analyses/nope01/ask", json={"question": "price?"}).status_code == 404
