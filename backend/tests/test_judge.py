"""Judge agent tests, offline."""

import pytest
from pydantic import ValidationError

from backend.agents.base import RunContext
from backend.agents.judge import JudgeAgent, JudgedRelation, JudgeOutput, JudgeTask
from backend.models.schemas import AgentName, Claim, ClaimGroup, DocumentMeta
from backend.tests.fakes import FakeProvider, make_settings, make_step

DOCS = [
    DocumentMeta(doc_id="a", title="A", source_name="Aurum", published="2026-01-14"),
    DocumentMeta(doc_id="b", title="B", source_name="Northbridge", published="2026-03-03"),
]


def claim(cid, doc, text, **kw):
    return Claim(claim_id=cid, doc_id=doc, text=text, quote=text, paragraph_index=0,
                 subject="2027 gold price", **kw)


A = claim("a1", "a", "Gold averages $3,450/oz in 2027", norm_value=3450, norm_unit="usd_per_oz")
B = claim("b1", "b", "Gold averages $2,900/oz in 2027", norm_value=2900, norm_unit="usd_per_oz")


def run(claims, relations=None):
    provider = FakeProvider({JudgeOutput: lambda p: JudgeOutput(relations=relations or [])})
    _, step, manager = make_step(AgentName.JUDGE)
    task = JudgeTask(
        group=ClaimGroup(group_id="g01", claim_ids=[c.claim_id for c in claims], subject="2027 gold price"),
        claims=claims,
        documents=DOCS,
    )
    findings = JudgeAgent().run(task, RunContext(provider=provider, settings=make_settings(), step=step))
    manager.__exit__(None, None, None)
    return findings, provider


def rel(verdict, ids, ctype=None, conf=0.8):
    return JudgedRelation(verdict=verdict, claim_ids=ids, contradiction_type=ctype,
                          confidence=conf, rationale="r")


def test_single_source_group_is_unique_without_a_model_call():
    findings, provider = run([A])
    assert [f.kind for f in findings] == ["UNIQUE"]
    assert provider.prompts == []
    assert "Aurum" in findings[0].rationale


def test_contradiction_becomes_finding_with_evidence():
    findings, _ = run([A, B], [rel("CONTRADICT", ["a1", "b1"], "NUMERIC", 0.9)])
    (f,) = findings
    assert f.kind == "CONTRADICTION" and f.contradiction_type == "NUMERIC"
    assert f.verifier_status == "NOT_CHECKED"
    assert {e.doc_id for e in f.evidence} == {"a", "b"}
    assert f.confidence == 0.9


def test_agreement_becomes_consensus_with_no_type():
    findings, _ = run([A, B], [rel("AGREE", ["a1", "b1"], "DIRECT")])
    assert findings[0].kind == "CONSENSUS"
    assert findings[0].contradiction_type is None


def test_invented_claim_ids_are_ignored():
    findings, _ = run([A, B], [rel("CONTRADICT", ["a1", "b1", "zz99"], "NUMERIC")])
    assert findings[0].claim_ids == ["a1", "b1"]


def test_relation_citing_one_document_is_dropped():
    findings, _ = run([A, B], [rel("CONTRADICT", ["a1"], "NUMERIC")])
    assert findings == []


def test_confidence_is_clamped():
    findings, _ = run([A, B], [rel("AGREE", ["a1", "b1"], conf=1.4)])
    assert findings[0].confidence == 1.0


def test_contradict_without_type_fails_validation():
    """Triggers provider self-correction rather than a silently untyped finding."""
    with pytest.raises(ValidationError, match="contradiction_type is required"):
        JudgedRelation(verdict="CONTRADICT", claim_ids=["a1"], confidence=0.5, rationale="r")


def test_prompt_carries_dates_and_conditions_but_not_normalized_figures():
    """Normalized figures are the verifier's tool, not the judge's."""
    conditional = claim("b2", "b", "Gold tests $3,800 if DXY < 95", conditions="If the dollar index falls below 95")
    _, provider = run([A, conditional], [rel("AGREE", ["a1", "b2"])])
    prompt = provider.calls_for(JudgeOutput)[0]
    assert "published 2026-01-14" in prompt and "published 2026-03-03" in prompt
    assert "stated condition: If the dollar index falls below 95" in prompt
    assert "usd_per_oz" not in prompt


A2 = claim("a2", "a", "Gold should strengthen in 2027")
B2 = claim("b2", "b", "Gold will weaken in 2027")
DOCS.append(DocumentMeta(doc_id="c", title="C", source_name="Meridian", published="2026-06-22"))
C1 = claim("c1", "c", "Gold averages $2,600/oz in 2027", norm_value=2600, norm_unit="usd_per_oz")


def test_one_clash_seen_from_two_angles_becomes_one_finding():
    findings, _ = run(
        [A, B, A2, B2],
        [
            rel("CONTRADICT", ["a2", "b2"], "DIRECT", 0.9),
            rel("CONTRADICT", ["a1", "b1"], "NUMERIC", 0.9),
        ],
    )
    (f,) = findings
    assert f.finding_id == "g01_f1"
    assert f.contradiction_type == "DIRECT"  # tie: the judge's first wins
    assert f.claim_ids == ["a2", "b2", "a1", "b1"]
    assert len(f.evidence) == 4


def test_merge_lets_the_more_confident_type_lead():
    findings, _ = run(
        [A, B, A2, B2],
        [
            rel("CONTRADICT", ["a2", "b2"], "DIRECT", 0.6),
            rel("CONTRADICT", ["a1", "b1"], "NUMERIC", 0.9),
        ],
    )
    (f,) = findings
    assert f.finding_id == "g01_f1"
    assert f.contradiction_type == "NUMERIC" and f.confidence == 0.9
    assert f.claim_ids[:2] == ["a1", "b1"]


def test_clashes_about_different_periods_stay_separate():
    # Live-run regression: "two cuts in 2027 vs none" and "4.25% vs 3.75% at
    # end-2026" landed in one Fed group. Merged, the verifier ruled on the
    # pair as one timing case and the genuine 2027 clash was lost.
    cuts_a = claim("a3", "a", "The Fed cuts twice in 2027", time_ref="2027")
    cuts_b = claim("b3", "b", "The Fed holds through 2027", time_ref="2027")
    rate_a = claim("a4", "a", "Funds rate ends 2026 at 4.25%", time_ref="end-2026")
    rate_b = claim("b4", "b", "Funds rate ends 2026 at 3.75%", time_ref=" End-2026 ")
    findings, _ = run(
        [cuts_a, cuts_b, rate_a, rate_b],
        [
            rel("CONTRADICT", ["a3", "b3"], "DIRECT", 0.9),
            rel("CONTRADICT", ["a4", "b4"], "NUMERIC", 0.9),
        ],
    )
    assert [(f.contradiction_type, f.claim_ids) for f in findings] == [
        ("DIRECT", ["a3", "b3"]),
        ("NUMERIC", ["a4", "b4"]),
    ]


def test_same_period_said_differently_still_merges():
    a = claim("a3", "a", "Jewellery demand strengthens", time_ref="2027")
    b = claim("b3", "b", "Jewellery demand weakens", time_ref="2027")
    a2 = claim("a4", "a", "Jewellery demand up high single digits", time_ref=" 2027")
    b2 = claim("b4", "b", "Jewellery demand down mid single digits", time_ref="2027 ")
    findings, _ = run(
        [a, b, a2, b2],
        [
            rel("CONTRADICT", ["a3", "b3"], "DIRECT", 0.9),
            rel("CONTRADICT", ["a4", "b4"], "NUMERIC", 0.8),
        ],
    )
    (f,) = findings
    assert f.claim_ids == ["a3", "b3", "a4", "b4"]


def test_soft_candidates_are_never_folded_into_a_hard_clash():
    findings, _ = run(
        [A, B, A2, B2],
        [
            rel("CONTRADICT", ["a1", "b1"], "NUMERIC", 0.9),
            rel("CONTRADICT", ["a2", "b2"], "TEMPORAL", 0.9),
        ],
    )
    assert [f.contradiction_type for f in findings] == ["NUMERIC", "TEMPORAL"]


def test_clashes_between_different_sources_stay_separate():
    findings, _ = run(
        [A, B, C1],
        [
            rel("CONTRADICT", ["a1", "b1"], "NUMERIC", 0.9),
            rel("CONTRADICT", ["a1", "c1"], "NUMERIC", 0.9),
        ],
    )
    assert len(findings) == 2


def test_finding_subject_prefers_the_claims_own_subject():
    from backend.agents.judge import finding_subject

    def c(subject):
        return type("C", (), {"subject": subject})()

    members = [c("european ev sales growth forecast"), c("european ev sales growth")]
    assert finding_subject(members, "electric vehicle sales") == "european ev sales growth"
    assert finding_subject([], "electric vehicle sales") == "electric vehicle sales"


def test_merge_treats_an_unstated_period_as_matching_any():
    from backend.agents.evidence import merge_findings, periods, periods_compatible
    from backend.models.schemas import Claim, Finding

    def claim(cid, doc, para, time_ref):
        return Claim(claim_id=cid, doc_id=doc, text=cid, quote=cid, paragraph_index=para,
                     subject="jewellery", time_ref=time_ref)

    claims = {c.claim_id: c for c in [
        claim("b1", "b", 7, "2027"), claim("c1", "c", 10, "2027"),
        claim("b2", "b", 7, None), claim("c2", "c", 10, None),
        claim("b3", "b", 7, "end-2026"), claim("c3", "c", 10, "end-2026"),
    ]}

    def finding(fid, ids, confidence=0.9):
        return Finding(finding_id=fid, kind="CONTRADICTION", contradiction_type="DIRECT",
                       claim_ids=ids, confidence=confidence, rationale=fid)

    def place(f):
        return frozenset((claims[i].doc_id, claims[i].paragraph_index) for i in f.claim_ids)

    def same_period(a, b):
        return periods_compatible(periods([claims[i] for i in a.claim_ids]),
                                  periods([claims[i] for i in b.claim_ids]))

    merged = merge_findings(
        [finding("f1", ["b1", "c1"]), finding("f2", ["b2", "c2"]), finding("f3", ["b3", "c3"])],
        claims, place, same_period,
    )
    assert [f.finding_id for f in merged] == ["f1", "f3"]
    assert merged[0].claim_ids == ["b1", "c1", "b2", "c2"]
    assert not periods_compatible(frozenset({"2027"}), frozenset({"end-2026"}))
    assert periods_compatible(frozenset({"2027"}), frozenset({"", "2027"}))
