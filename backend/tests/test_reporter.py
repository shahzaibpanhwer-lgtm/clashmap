"""Reporter agent tests, offline."""

from backend.agents.base import RunContext
from backend.agents.reporter import (
    DraftTakeaway,
    ReporterAgent,
    ReporterOutput,
    build_matrix,
)
from backend.models.schemas import (
    AgentName,
    AnalysisResult,
    Claim,
    DocumentMeta,
    EvidenceRef,
    Finding,
)
from backend.tests.fakes import FakeProvider, make_settings, make_step


def claim(cid, doc, quote):
    return Claim(claim_id=cid, doc_id=doc, text=quote, quote=quote,
                 paragraph_index=0, subject="s")


CLAIMS = [
    claim("a1", "a", "Gold averages $3,450/oz in 2027"),
    claim("b1", "b", "The 2027 average is $2,900/oz"),
    claim("a2", "a", "Central banks keep buying"),
    claim("b2", "b", "Official sector demand stays strong"),
    claim("a3", "a", "1,180 tonnes bought in 2026"),
    claim("b3", "b", "roughly 1.18kt in 2026"),
    claim("a4", "a", "Fed funds 4.25% at end-2026"),
    claim("b4", "b", "Following the March cut, 3.75%"),
    claim("b5", "b", "Gold-silver ratio near 80"),
]


def finding(fid, kind, ids, status="NOT_CHECKED", ctype=None, conf=0.8, reason=None):
    return Finding(
        finding_id=fid, kind=kind, contradiction_type=ctype, subject=fid,
        claim_ids=ids, confidence=conf, verifier_status=status,
        verifier_reason=reason, rationale=f"{fid} rationale",
        evidence=[EvidenceRef(claim_id=i, doc_id=i[0], quote=i, paragraph_index=0) for i in ids],
    )


FINDINGS = [
    finding("price", "CONTRADICTION", ["a1", "b1"], "CONFIRMED", "NUMERIC", 0.9),
    finding("banks", "CONSENSUS", ["a2", "b2"]),
    finding("scale", "CONTRADICTION", ["a3", "b3"], "REJECTED", "NUMERIC", 0.7,
            "The figures match after unit normalization."),
    finding("rates", "CONTRADICTION", ["a4", "b4"], "DOWNGRADED", "TEMPORAL", 0.8),
    finding("ratio", "UNIQUE", ["b5"], conf=1.0),
]


def result(findings=FINDINGS):
    return AnalysisResult(
        analysis_id="x",
        documents=[
            DocumentMeta(doc_id="a", title="A", source_name="Aurum", published="2026-01-14"),
            DocumentMeta(doc_id="b", title="B", source_name="Northbridge", published="2026-03-03"),
        ],
        claims=CLAIMS,
        findings=findings,
    )


def run(handler, data=None):
    provider = FakeProvider({ReporterOutput: handler})
    tracer, step, manager = make_step(AgentName.REPORTER)
    report = ReporterAgent().run(
        data or result(), RunContext(provider=provider, settings=make_settings(), step=step)
    )
    manager.__exit__(None, None, None)
    return report, provider, tracer.snapshot()[0]


def says(*takeaways, summary="Aurum and Northbridge disagree on the 2027 price."):
    return lambda prompt: ReporterOutput(
        executive_summary=summary,
        takeaways=[DraftTakeaway(text=t, finding_ids=ids, importance=imp)
                   for t, ids, imp in takeaways],
    )


def test_prompt_never_shows_a_rejected_finding():
    _, provider, _ = run(says(("x", ["price"], 0.9)))
    prompt = provider.calls_for(ReporterOutput)[0]
    assert "[price]" in prompt and "[banks]" in prompt and "[rates]" in prompt
    assert "[scale]" not in prompt
    assert "1.18kt" not in prompt
    assert "1 apparent disagreement(s) were checked and found not to be real" in prompt


def test_unverified_contradictions_are_marked_for_the_model():
    data = result([finding("price", "CONTRADICTION", ["a1", "b1"], "NOT_CHECKED", "NUMERIC")])
    _, provider, _ = run(says(("x", ["price"], 0.9)), data)
    assert "(NUMERIC, UNVERIFIED)" in provider.calls_for(ReporterOutput)[0]


def test_takeaways_cite_only_live_findings():
    report, _, step = run(says(
        ("Price is contested.", ["price", "invented"], 0.9),
        ("Scale clash!", ["scale"], 0.8),          # rejected: citation removed, dropped
        ("Banks agree.", ["banks"], 1.7),          # importance clamped
    ))
    assert [t.text for t in report.takeaways] == ["Price is contested.", "Banks agree."]
    assert [t.rank for t in report.takeaways] == [1, 2]
    assert report.takeaways[0].finding_ids == ["price"]
    assert report.takeaways[1].importance == 1.0
    assert step.detail["citations_dropped"] == 2
    assert not report.used_fallback


def test_takeaways_are_capped():
    many = [(f"t{n}", ["price"], 0.5) for n in range(10)]
    report, _, _ = run(says(*many))
    assert len(report.takeaways) == 6


def test_model_failure_gives_a_plain_report_and_a_warning():
    def down(prompt):
        raise RuntimeError("503")

    report, _, step = run(down)
    assert report.used_fallback
    assert "2 sources compared: Aurum, Northbridge." in report.executive_summary
    assert "genuinely disagree on 1 point(s): price" in report.executive_summary
    assert "1 apparent difference(s) are explained" in report.executive_summary
    assert report.takeaways[0].finding_ids == ["price"]
    assert "Aurum vs Northbridge" in report.takeaways[0].text
    assert all("scale" not in t.finding_ids for t in report.takeaways)
    assert "without the model" in report.warnings[0]
    assert step.detail["fallback"] == 1


def test_wholly_ungrounded_output_falls_back():
    report, _, _ = run(says(("Made up.", ["nope"], 0.9)))
    assert report.used_fallback


def test_matrix_orders_rows_and_maps_sources_to_claims():
    rows = build_matrix(result())
    assert [r.verdict for r in rows] == [
        "contradiction", "explained", "consensus", "unique", "rejected",
    ]
    assert rows[0].cells == {"a": ["a1"], "b": ["b1"]}
    assert rows[3].cells == {"b": ["b5"]}
    assert rows[4].verifier_status == "REJECTED"
    assert [r.row_id for r in rows] == ["r1", "r2", "r3", "r4", "r5"]


def test_a_contradiction_the_model_skipped_is_added_back():
    report, _, step = run(says(("Banks agree.", ["banks"], 0.9)))
    assert [t.finding_ids for t in report.takeaways] == [["banks"], ["price"]]
    assert report.takeaways[1].text == "Sources disagree on price (Aurum vs Northbridge)."
    assert report.takeaways[1].rank == 2
    assert step.detail["contradictions_added"] == 1


def test_fallback_names_each_agreed_subject_once():
    twice = FINDINGS + [finding("banks", "CONSENSUS", ["a2", "b2"], conf=0.5)]
    report, _, _ = run(lambda p: (_ for _ in ()).throw(RuntimeError("503")), result(twice))
    assert report.executive_summary.count("banks") == 1
    assert [t.text for t in report.takeaways].count("Sources agree on banks.") == 1
