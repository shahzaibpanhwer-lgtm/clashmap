"""The one-prompt baseline is scored by the same metrics as the pipeline."""

from backend.eval.baseline import (
    BaselineEvidence,
    BaselineFinding,
    BaselineOutput,
    build_prompt,
    run_baseline,
)
from backend.eval.metrics import evaluate
from backend.ingest.sample_data import load_suite
from backend.tests.fakes import FakeProvider


def _answer(findings):
    return lambda prompt: BaselineOutput(findings=findings)


def test_prompt_holds_every_document_with_its_date():
    documents, _ = load_suite("gold_2027")
    prompt = build_prompt(documents)
    for d in documents:
        assert f'<document id="{d.meta.doc_id}">' in prompt
        assert d.meta.published in prompt
    assert "TEMPORAL" in prompt and "{{" not in prompt


def test_baseline_findings_are_scored_and_quotes_audited():
    documents, key = load_suite("gold_2027")
    entry = next(e for e in key["expected_findings"] if e.get("is_true_contradiction"))
    (doc_a, phrases_a), (doc_b, phrases_b) = list(entry["match_phrases"].items())[:2]
    text = {d.meta.doc_id: d.text for d in documents}

    def sentence(doc_id, phrase):
        body = text[doc_id]
        at = body.index(phrase)
        start = max(body.rfind(". ", 0, at) + 2, body.rfind("\n", 0, at) + 1)
        end = body.find(".", at)
        return body[start:end]

    real = BaselineFinding(
        kind="CONTRADICTION",
        contradiction_type=entry["contradiction_type"],
        subject=entry["subject"],
        explanation="They disagree.",
        evidence=[
            BaselineEvidence(doc_id=doc_a, statement="A says", quote=sentence(doc_a, phrases_a[0])),
            BaselineEvidence(doc_id=doc_b, statement="B says", quote=sentence(doc_b, phrases_b[0])),
        ],
    )
    invented = BaselineFinding(
        kind="CONTRADICTION",
        contradiction_type="DIRECT",
        subject="made up",
        explanation="Invented.",
        evidence=[
            BaselineEvidence(doc_id=doc_a, statement="x", quote="Our analysts expect a dramatic collapse in demand"),
            BaselineEvidence(doc_id=doc_b, statement="y", quote=sentence(doc_b, phrases_b[0])),
        ],
    )
    provider = FakeProvider({BaselineOutput: _answer([real, invented])})
    run = run_baseline(documents, provider, model="m", topic="gold_2027")

    report = evaluate(run.result, key)
    assert report.after.found == 1
    assert report.after.asserted == 2
    assert run.audit.total == 4
    assert run.audit.count("not_found") == 1
    # the invented finding is dropped when only grounded findings count
    assert [f.subject for f in run.grounded.findings] == [entry["subject"]]
    assert all(f.verifier_status == "NOT_CHECKED" for f in run.result.findings)


def test_evidence_for_an_unknown_document_is_ignored():
    documents, _ = load_suite("gold_2027")
    finding = BaselineFinding(
        kind="UNIQUE", subject="s", explanation="e",
        evidence=[BaselineEvidence(doc_id="nope", statement="s", quote="some words here")],
    )
    run = run_baseline(documents, FakeProvider({BaselineOutput: _answer([finding])}), model="m")
    assert run.result.claims == [] and run.audit.total == 0
    assert run.grounded.findings == []
