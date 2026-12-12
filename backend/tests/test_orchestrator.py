"""The whole pipeline, offline: scripted model answers, real agents and stages.

These pin down how the stages hand off to each other and, above all, how a
run degrades when the model is unavailable: a missing document or an
unjudged subject must reach the reader as a warning, never vanish silently.
"""

from __future__ import annotations

import re

from backend.agents.aligner import AlignmentDecision
from backend.agents.extractor import ExtractedClaim, ExtractorOutput
from backend.agents.judge import JudgedRelation, JudgeOutput
from backend.agents.reporter import DraftTakeaway, ReporterOutput
from backend.agents.verifier import VerifierChecks
from backend.ingest.parsers import build_document
from backend.models.schemas import AgentName, AnalysisStatus
from backend.pipeline.orchestrator import Pipeline
from backend.tests.fakes import FakeProvider, make_settings

SOURCES = {
    "a": ("Alpha Research", "2026-01-14", "$3,450/oz"),
    "b": ("Beta Capital", "2026-03-03", "$2,900/oz"),
    "c": ("Gamma Advisors", "2026-06-22", "$3,500/oz"),
}


def doc(doc_id: str):
    source, published, price = SOURCES[doc_id]
    text = f"We expect gold to average {price} in 2027 in our base case scenario."
    return build_document(
        text, doc_id=doc_id, title=f"{source} outlook", source_name=source,
        published=published,
    )


def extractor_says(fail_for: set[str] = frozenset(), error: str = "503 UNAVAILABLE: high demand"):
    def handle(prompt: str) -> ExtractorOutput:
        for doc_id, (source, _, price) in SOURCES.items():
            if source in prompt:
                if source in fail_for:
                    raise RuntimeError(error)
                value = float(price.strip("$/oz").replace(",", ""))
                return ExtractorOutput(claims=[ExtractedClaim(
                    text=f"Gold averages {price} in 2027.",
                    quote=f"We expect gold to average {price} in 2027",
                    paragraph_index=0, subject="2027 gold price",
                    value=value, unit="usd/oz", time_ref="2027",
                )])
        raise AssertionError("prompt names no known source")
    return handle


def claim_ids(prompt: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"\b[abc]_c\d+\b", prompt)))


def judge_says(prompt: str) -> JudgeOutput:
    ids = claim_ids(prompt)
    return JudgeOutput(relations=[JudgedRelation(
        verdict="CONTRADICT", claim_ids=ids, contradiction_type="NUMERIC",
        confidence=0.9, rationale="Different 2027 averages.",
    )])


def pipeline(overrides: dict | None = None) -> tuple[Pipeline, FakeProvider]:
    handlers = {
        ExtractorOutput: extractor_says(),
        AlignmentDecision: lambda p: AlignmentDecision(
            same_subject=True, subject="2027 gold price", excluded_claim_ids=[],
            reasoning="All forecast the 2027 average.",
        ),
        JudgeOutput: judge_says,
        ReporterOutput: lambda p: ReporterOutput(
            executive_summary="Alpha and Beta disagree on the 2027 average.",
            takeaways=[DraftTakeaway(
                text="Treat the 2027 average as contested.",
                finding_ids=re.findall(r"\[(g\w+)\]", p), importance=0.9,
            )],
        ),
        VerifierChecks: lambda p: VerifierChecks(
            same_subject=True, figures_equivalent=False, different_conditions=False,
            newer_source_cites_development=False,
            older_source_predates_development=False, different_periods=False, both_can_be_true=False,
            clash_type="NUMERIC", confidence=0.85,
            reason="Unconditional forecasts for the same year that differ.",
        ),
    }
    handlers.update(overrides or {})
    provider = FakeProvider(handlers)  # one shared vector: everything aligns
    return Pipeline(provider=provider, settings=make_settings()), provider


def test_full_run_produces_a_verified_contradiction_with_evidence():
    pipe, _ = pipeline()
    result = pipe.run([doc("a"), doc("b")])

    assert result.status is AnalysisStatus.COMPLETE, result.error
    assert result.warnings == []
    (finding,) = result.contradictions()
    assert finding.verifier_status == "CONFIRMED"
    assert {e.doc_id for e in finding.evidence} == {"a", "b"}
    assert [s.agent for s in result.trace] == [
        AgentName.INGEST, AgentName.EXTRACTOR, AgentName.ALIGNER,
        AgentName.JUDGE, AgentName.VERIFIER, AgentName.REPORTER,
    ]
    assert result.executive_summary.startswith("Alpha and Beta")
    (takeaway,) = result.takeaways
    assert takeaway.finding_ids == [finding.finding_id]
    (row,) = result.matrix
    assert row.verdict == "contradiction" and set(row.cells) == {"a", "b"}


def test_one_unreadable_document_is_a_warning_not_a_crash():
    pipe, _ = pipeline({ExtractorOutput: extractor_says({"Gamma Advisors"})})
    result = pipe.run([doc("a"), doc("b"), doc("c")])

    assert result.status is AnalysisStatus.COMPLETE, result.error
    assert {c.doc_id for c in result.claims} == {"a", "b"}
    assert any("Gamma Advisors" in w for w in result.warnings)
    extractor = next(s for s in result.trace if s.agent is AgentName.EXTRACTOR)
    assert extractor.detail["documents_failed"] == 1


def test_run_fails_when_fewer_than_two_documents_survive():
    pipe, _ = pipeline({ExtractorOutput: extractor_says({"Beta Capital"})})
    result = pipe.run([doc("a"), doc("b")])

    assert result.status is AnalysisStatus.FAILED
    assert "at least two" in result.error


def test_a_spent_daily_quota_is_named_with_the_fix():
    quota = "429 RESOURCE_EXHAUSTED: Quota exceeded for metric: generate requests per day"
    pipe, _ = pipeline({ExtractorOutput: extractor_says({"Beta Capital"}, error=quota)})
    result = pipe.run([doc("a"), doc("b")])

    assert result.status is AnalysisStatus.FAILED
    assert "daily quota" in result.error and "MODEL_FALLBACKS" in result.error
    assert any("free daily quota is used up" in w for w in result.warnings)


def test_unjudged_subjects_are_reported():
    def judge_down(prompt: str) -> JudgeOutput:
        raise RuntimeError("503 UNAVAILABLE")

    pipe, _ = pipeline({JudgeOutput: judge_down})
    result = pipe.run([doc("a"), doc("b")])

    assert result.status is AnalysisStatus.COMPLETE
    assert result.contradictions() == []
    assert any("could not be judged" in w for w in result.warnings)


def test_unverified_contradictions_are_reported():
    def verifier_down(prompt: str) -> VerifierChecks:
        raise RuntimeError("429 per day")

    pipe, _ = pipeline({VerifierChecks: verifier_down})
    result = pipe.run([doc("a"), doc("b")])

    (finding,) = result.contradictions()
    assert finding.verifier_status == "NOT_CHECKED"
    assert any("could not be verified" in w for w in result.warnings)


def test_stop_after_halts_the_pipeline():
    pipe, provider = pipeline()
    result = pipe.run([doc("a"), doc("b")], stop_after=AgentName.ALIGNER)

    assert result.status is AnalysisStatus.COMPLETE
    assert result.findings == []
    assert provider.calls_for(JudgeOutput) == []


def _clash(fid, ids, ctype, confidence):
    from backend.models.schemas import Finding

    return Finding(finding_id=fid, kind="CONTRADICTION", contradiction_type=ctype,
                   subject=fid, claim_ids=ids, confidence=confidence, rationale=fid)


def _claim(cid, doc_id, time_ref=None):
    from backend.models.schemas import Claim

    return Claim(claim_id=cid, doc_id=doc_id, text=cid, quote=cid,
                 paragraph_index=0, subject="s", time_ref=time_ref)


def _verify(findings, claims, docs):
    from backend.models.schemas import AnalysisResult
    from backend.pipeline.trace import Tracer

    pipe, _ = pipeline()
    result = AnalysisResult(analysis_id="x", claims=claims, findings=findings,
                            documents=[d.meta for d in docs])
    tracer = Tracer()
    out = pipe._verify(result, docs, tracer)
    return out, tracer.snapshot()[0]


def test_one_clash_under_two_subjects_becomes_one_card():
    claims = [_claim(c, c[0]) for c in ("a_c01", "a_c02", "b_c01", "b_c02")]
    findings = [
        _clash("g1_f1", ["a_c01", "b_c01"], "DIRECT", 0.9),
        _clash("g2_f1", ["a_c02", "b_c02"], "NUMERIC", 0.8),
    ]
    out, step = _verify(findings, claims, [doc("a"), doc("b")])

    (merged,) = out
    assert merged.finding_id == "g1_f1"
    assert merged.claim_ids == ["a_c01", "b_c01", "a_c02", "b_c02"]
    assert step.detail["duplicates_merged"] == 1
    assert step.detail["confirmed"] == 1


def test_clashes_sharing_only_one_source_paragraph_stay_separate():
    claims = [_claim(c, c[0]) for c in ("a_c01", "b_c01", "c_c01")]
    findings = [
        _clash("g1_f1", ["a_c01", "b_c01"], "NUMERIC", 0.9),
        _clash("g2_f1", ["a_c01", "c_c01"], "NUMERIC", 0.9),
    ]
    out, step = _verify(findings, claims, [doc("a"), doc("b"), doc("c")])
    assert len(out) == 2
    assert "duplicates_merged" not in step.detail


def test_clashes_about_different_periods_in_one_paragraph_stay_separate():
    claims = [
        _claim("a_c01", "a", "2027"), _claim("b_c01", "b", "2027"),
        _claim("a_c02", "a", "end-2026"), _claim("b_c02", "b", "End-2026"),
    ]
    findings = [
        _clash("g1_f1", ["a_c01", "b_c01"], "DIRECT", 0.9),
        _clash("g1_f2", ["a_c02", "b_c02"], "NUMERIC", 0.9),
    ]
    out, step = _verify(findings, claims, [doc("a"), doc("b")])
    assert [f.finding_id for f in out] == ["g1_f1", "g1_f2"]
    assert "duplicates_merged" not in step.detail


def test_rerun_report_replaces_a_fallback_report():
    pipe, provider = pipeline()
    result = pipe.run([doc("a"), doc("b")])
    result.executive_summary = "plain"
    result.warnings.append("The summary was written without the model (ServerError).")

    again = pipe.rerun_report(result)
    assert again.executive_summary.startswith("Alpha and Beta")
    assert again.warnings == []
    assert [s.agent for s in again.trace].count(AgentName.REPORTER) == 1
    assert again.trace[-1].step_index == 5


def test_an_invalid_key_is_named_in_the_warning():
    bad_key = "400 INVALID_ARGUMENT: API key not valid. Please pass a valid API key."
    pipe, _ = pipeline({ExtractorOutput: extractor_says({"Alpha Research", "Beta Capital"}, error=bad_key)})
    result = pipe.run([doc("a"), doc("b")])

    assert result.status is AnalysisStatus.FAILED
    assert "API key was rejected" in result.error
    assert all("API key was rejected" in w for w in result.warnings)
