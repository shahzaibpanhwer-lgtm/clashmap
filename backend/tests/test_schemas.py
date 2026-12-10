"""Schema validation tests."""

import pytest
from pydantic import ValidationError

from backend.models.schemas import (
    AnalysisResult,
    AnalysisStatus,
    Claim,
    ClaimGroup,
    DocumentMeta,
    EvidenceRef,
    Finding,
    Takeaway,
)


def make_claim(**kwargs) -> Claim:
    base = dict(
        claim_id="c1",
        doc_id="d1",
        text="Gold averages $3,450/oz in 2027.",
        quote="We forecast gold averaging $3,450/oz in 2027",
        paragraph_index=3,
        subject="2027 average gold price",
    )
    return Claim(**{**base, **kwargs})


def test_claim_minimal_fields():
    claim = make_claim()
    assert claim.value is None
    assert claim.norm_value is None


def test_claim_rejects_negative_paragraph_index():
    with pytest.raises(ValidationError):
        make_claim(paragraph_index=-1)


def test_finding_confidence_is_bounded():
    for bad in (-0.1, 1.1):
        with pytest.raises(ValidationError):
            Finding(finding_id="f", kind="CONTRADICTION", confidence=bad)


def test_finding_rejects_unknown_kind():
    with pytest.raises(ValidationError):
        Finding(finding_id="f", kind="MAYBE")


def test_finding_rejects_unknown_contradiction_type():
    with pytest.raises(ValidationError):
        Finding(
            finding_id="f", kind="CONTRADICTION", contradiction_type="VIBES"
        )


def test_finding_defaults_to_unchecked():
    assert Finding(finding_id="f", kind="CONSENSUS").verifier_status == "NOT_CHECKED"


@pytest.mark.parametrize(
    ("status", "live"),
    [("CONFIRMED", True), ("DOWNGRADED", True), ("NOT_CHECKED", True), ("REJECTED", False)],
)
def test_is_live_excludes_only_rejected(status, live):
    finding = Finding(finding_id="f", kind="CONTRADICTION", verifier_status=status)
    assert finding.is_live is live


def test_takeaway_rank_starts_at_one():
    with pytest.raises(ValidationError):
        Takeaway(takeaway_id="t", text="x", rank=0)


def test_analysis_result_views():
    claims = [make_claim(claim_id="c1"), make_claim(claim_id="c2", doc_id="d2")]
    findings = [
        Finding(
            finding_id="f1",
            kind="CONTRADICTION",
            contradiction_type="NUMERIC",
            verifier_status="CONFIRMED",
        ),
        Finding(
            finding_id="f2",
            kind="CONTRADICTION",
            contradiction_type="CONDITIONAL",
            verifier_status="REJECTED",
        ),
        Finding(finding_id="f3", kind="CONSENSUS"),
    ]
    result = AnalysisResult(analysis_id="a1", claims=claims, findings=findings)

    assert {f.finding_id for f in result.live_findings()} == {"f1", "f3"}
    assert [f.finding_id for f in result.contradictions()] == ["f1"]
    assert [f.finding_id for f in result.rejected()] == ["f2"]
    assert result.claim_by_id("c2").doc_id == "d2"
    assert result.claim_by_id("nope") is None


def test_analysis_result_round_trips_through_json():
    """The API serializes this wholesale; it must survive the trip."""
    result = AnalysisResult(
        analysis_id="a1",
        status=AnalysisStatus.COMPLETE,
        documents=[DocumentMeta(doc_id="d1", title="T")],
        claims=[make_claim()],
        groups=[ClaimGroup(group_id="g1", claim_ids=["c1"], subject="s")],
        findings=[
            Finding(
                finding_id="f1",
                kind="CONTRADICTION",
                contradiction_type="DIRECT",
                confidence=0.9,
                evidence=[
                    EvidenceRef(
                        claim_id="c1", doc_id="d1", quote="q", paragraph_index=0
                    )
                ],
            )
        ],
        takeaways=[Takeaway(takeaway_id="t1", text="x", rank=1)],
    )
    restored = AnalysisResult.model_validate_json(result.model_dump_json())
    assert restored.analysis_id == "a1"
    assert restored.status is AnalysisStatus.COMPLETE
    assert restored.findings[0].evidence[0].quote == "q"
