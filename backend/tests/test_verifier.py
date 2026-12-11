"""Verifier agent tests, offline."""

import pytest
from pydantic import ValidationError

from backend.agents.base import RunContext
from backend.agents.verifier import (
    VerificationTask,
    VerifierAgent,
    VerifierChecks,
    VerifierDecision,
    _parse_date,
    compare_figures,
    revision_cues,
)
from backend.ingest.parsers import build_document
from backend.models.schemas import AgentName, Claim, Finding
from backend.tests.fakes import FakeProvider, make_settings, make_step

DOC_A = build_document(
    "# A\n\nPublished: 2026-01-14\n\n## Rates\n\nFor end-2026 we see the fed funds rate finishing at 4.25%.",
    doc_id="a",
)
DOC_C = build_document(
    "# C\n\nPublished: 2026-06-22\n\n## Rates\n\nFollowing the March cut, we now see the fed funds rate ending 2026 at 3.75%. This replaces our January projection of 4.25%.",
    doc_id="c",
)


def claim(cid, doc, quote, value=None, unit=None, **kw):
    return Claim(claim_id=cid, doc_id=doc, text=quote, quote=quote, paragraph_index=3,
                 subject="s", norm_value=value, norm_unit=unit, **kw)


def checks(**answers):
    """Model answers for a genuine clash, overridden per test."""
    base = dict(same_subject=True, figures_equivalent=False, different_conditions=False,
                newer_source_cites_development=False,
                older_source_predates_development=False, different_periods=False,
                both_can_be_true=False, clash_type="NUMERIC", confidence=0.8, reason="r")
    base.update(answers)
    return VerifierChecks(**base)


def finding(ctype="NUMERIC", ids=("a1", "c1")):
    return Finding(finding_id="f1", kind="CONTRADICTION", contradiction_type=ctype,
                   subject="fed funds rate end-2026", claim_ids=list(ids),
                   confidence=0.9, rationale="Different figures.")


def run(claims, f, decide=None):
    def default(prompt):
        raise AssertionError("model should not have been called")

    provider = FakeProvider({VerifierChecks: decide or default})
    tracer, step, manager = make_step(AgentName.VERIFIER)
    out = VerifierAgent().run(
        VerificationTask(finding=f, claims=claims, documents=[DOC_A, DOC_C]),
        RunContext(provider=provider, settings=make_settings(), step=step),
    )
    manager.__exit__(None, None, None)
    return out, provider, tracer.snapshot()[0]


def test_scale_trap_is_rejected_without_a_model_call():
    """GT-T3: 1,180 tonnes and 1.18kt are the same number. No LLM needed."""
    claims = [
        claim("a1", "a", "Central banks added 1,180 tonnes", 1180, "tonne"),
        claim("c1", "c", "purchases totalled roughly 1.18kt", 1180, "tonne"),
    ]
    out, provider, step = run(claims, finding("NUMERIC"))
    assert out.verifier_status == "REJECTED"
    assert "same figure" in out.verifier_reason
    assert provider.prompts == []
    assert step.detail["deterministic_rejections"] == 1
    assert out.original_confidence == 0.9


def test_differing_figures_go_to_the_model_with_the_gap_stated():
    claims = [
        claim("a1", "a", "fed funds rate finishing at 4.25%", 4.25, "percent"),
        claim("c1", "c", "fed funds rate ending 2026 at 3.75%", 3.75, "percent"),
    ]
    decide = lambda p: checks(newer_source_cites_development=True, older_source_predates_development=True, confidence=0.9, reason="C replaces A's January view.")
    out, provider, _ = run(claims, finding("NUMERIC"), decide)
    prompt = provider.calls_for(VerifierChecks)[0]
    assert "DIFFER by 11.8%" in prompt
    assert out.verifier_status == "DOWNGRADED"
    assert out.contradiction_type == "TEMPORAL"
    assert out.original_contradiction_type == "NUMERIC"


def test_prompt_includes_surrounding_context_and_which_source_is_newer():
    """The verifier must see what the judge did not: the paragraph around the quote."""
    claims = [
        claim("a1", "a", "fed funds rate finishing at 4.25%", 4.25, "percent"),
        claim("c1", "c", "fed funds rate ending 2026 at 3.75%", 3.75, "percent"),
    ]
    decide = lambda p: checks(newer_source_cites_development=True, older_source_predates_development=True, confidence=0.9, reason="r")
    _, provider, _ = run(claims, finding(), decide)
    prompt = provider.calls_for(VerifierChecks)[0]
    assert "This replaces our January projection" in prompt
    assert "## Rates" in prompt
    assert "c is the newer source, by 159 days" in prompt


def test_opposed_stances_are_not_auto_rejected_on_a_matching_figure():
    claims = [
        claim("a1", "a", "rates rise to 4%", 4, "percent", stance="positive"),
        claim("c1", "c", "rates fall to 4%", 4, "percent", stance="negative"),
    ]
    decide = lambda p: checks(clash_type="DIRECT", confidence=0.7, reason="r")
    out, provider, _ = run(claims, finding("DIRECT"), decide)
    assert len(provider.prompts) == 1
    assert out.verifier_status == "CONFIRMED"


def test_conditions_are_surfaced_as_facts():
    claims = [
        claim("a1", "a", "gold tests $3,800", 3800, "usd_per_oz", conditions="If DXY < 95"),
        claim("c1", "c", "gold retreats to $2,600", 2600, "usd_per_oz", conditions="Should DXY > 105"),
    ]
    decide = lambda p: checks(different_conditions=True, confidence=0.95, reason="Opposite scenarios.")
    out, provider, _ = run(claims, finding("NUMERIC"), decide)
    prompt = provider.calls_for(VerifierChecks)[0]
    assert "Stated condition for a1: 'If DXY < 95'" in prompt
    assert out.contradiction_type == "CONDITIONAL"


def test_model_failure_is_marked_unchecked_not_confirmed():
    claims = [
        claim("a1", "a", "x at 4.25%", 4.25, "percent"),
        claim("c1", "c", "x at 3.75%", 3.75, "percent"),
    ]

    def boom(prompt):
        raise RuntimeError("quota")

    out, _, _ = run(claims, finding(), boom)
    assert out.verifier_status == "NOT_CHECKED"
    assert out.is_live  # shown, flagged, never silently dropped
    assert "unavailable" in out.verifier_reason


@pytest.mark.parametrize(
    ("status", "ctype"),
    [("CONFIRMED", "TEMPORAL"), ("CONFIRMED", "CONDITIONAL"),
     ("DOWNGRADED", "DIRECT"), ("DOWNGRADED", "NUMERIC")],
)
def test_inconsistent_rulings_fail_validation(status, ctype):
    """These feed back to the model via self-correction."""
    with pytest.raises(ValidationError):
        VerifierDecision(status=status, contradiction_type=ctype, confidence=0.5, reason="r")


def test_compare_figures_only_pairs_across_documents():
    claims = [
        claim("a1", "a", "x", 10, "tonne"),
        claim("a2", "a", "y", 99, "tonne"),
        claim("c1", "c", "z", 10, "tonne"),
    ]
    results = compare_figures(claims, tolerance=0.02)
    pairs = {(r.left.claim_id, r.right.claim_id): r.result for r in results}
    assert pairs == {("a1", "c1"): "AGREE", ("a2", "c1"): "DIFFER"}


@pytest.mark.parametrize(
    ("raw", "iso"),
    [("2026-06-22", "2026-06-22"), ("14 January 2026", "2026-01-14"),
     ("March 2026", "2026-03-01"), ("not a date", None), (None, None)],
)
def test_parse_date(raw, iso):
    parsed = _parse_date(raw)
    assert (parsed.isoformat() if parsed else None) == iso


RATES = [
    claim("a1", "a", "fed funds rate finishing at 4.25%", 4.25, "percent"),
    claim("c1", "c", "fed funds rate ending 2026 at 3.75%", 3.75, "percent"),
]


def task_for(claims, documents=(DOC_A, DOC_C)):
    return VerificationTask(finding=finding(), claims=claims, documents=list(documents))


def test_revision_cue_in_the_newer_source_is_reported_as_a_fact():
    (fact,) = revision_cues(task_for(RATES))
    assert "c, the newer source (2026-06-22)" in fact
    assert '"Following the March cut' in fact
    assert "This replaces our January projection" in fact
    assert "Published earlier: a (2026-01-14)" in fact


def test_revision_cue_reaches_the_verifier_prompt():
    decide = lambda p: checks(newer_source_cites_development=True, older_source_predates_development=True, confidence=0.9, reason="r")
    _, provider, _ = run(RATES, finding(), decide)
    assert "Revision cue:" in provider.calls_for(VerifierChecks)[0]


def test_revision_language_in_the_OLDER_source_is_not_a_cue():
    older_revising = build_document(
        "# A\n\nPublished: 2026-01-14\n\n## Rates\n\nWe have revised our view: the fed funds rate finishes 2026 at 4.25%.",
        doc_id="a",
    )
    plain_newer = build_document(
        "# C\n\nPublished: 2026-06-22\n\n## Rates\n\nThe fed funds rate will end 2026 at 3.75%.",
        doc_id="c",
    )
    assert revision_cues(task_for(RATES, (older_revising, plain_newer))) == []


def test_no_cue_without_two_known_dates():
    undated = build_document(
        "# C\n\n## Rates\n\nx\n\nFollowing the March cut, we now see the rate at 3.75%.",
        doc_id="c",
    )
    assert revision_cues(task_for(RATES, (DOC_A, undated))) == []


@pytest.mark.parametrize(
    "answers, status, ctype, rule",
    [
        ({}, "CONFIRMED", "NUMERIC", "genuine_clash"),
        # Confirming keeps the judge's hard type rather than flipping it.
        ({"clash_type": "DIRECT"}, "CONFIRMED", "NUMERIC", "genuine_clash"),
        ({"same_subject": False}, "REJECTED", "NUMERIC", "different_subject"),
        ({"figures_equivalent": True}, "REJECTED", "NUMERIC", "figures_equivalent"),
        ({"different_conditions": True}, "DOWNGRADED", "CONDITIONAL", "different_conditions"),
        ({"newer_source_cites_development": True, "older_source_predates_development": True},
         "DOWNGRADED", "TEMPORAL", "older_view_predates_development"),
        # A development the older source had already seen does not make it stale.
        ({"newer_source_cites_development": True}, "CONFIRMED", "NUMERIC", "genuine_clash"),
        ({"different_periods": True}, "DOWNGRADED", "TEMPORAL", "different_periods"),
        ({"both_can_be_true": True}, "REJECTED", "NUMERIC", "both_can_be_true"),
    ],
)
def test_checks_decide_the_status(answers, status, ctype, rule):
    decision, applied = checks(**answers).decide("NUMERIC", revision_cue=True)
    assert (decision.status, decision.contradiction_type, applied) == (status, ctype, rule)


def test_checks_apply_in_order_not_by_majority():
    """Conditions outrank time: the earliest failing check decides."""
    decision, rule = checks(
        different_conditions=True, newer_source_cites_development=True, older_source_predates_development=True, different_periods=True
    ).decide("NUMERIC")
    assert (decision.contradiction_type, rule) == ("CONDITIONAL", "different_conditions")

    decision, rule = checks(same_subject=False, different_conditions=True).decide("NUMERIC")
    assert (decision.status, rule) == ("REJECTED", "different_subject")


def test_a_stale_forecast_is_downgraded_even_though_figures_differ():
    out, _, step = run(RATES, finding("NUMERIC"), lambda p: checks(
        newer_source_cites_development=True, older_source_predates_development=True))
    assert (out.verifier_status, out.contradiction_type) == ("DOWNGRADED", "TEMPORAL")
    assert step.detail["rule_older_view_predates_development"] == 1


def test_staleness_needs_the_deterministic_cue_too():
    """The model's timing answers alone never downgrade a contradiction."""
    stale = checks(newer_source_cites_development=True, older_source_predates_development=True)
    assert stale.decide("DIRECT", revision_cue=False)[0].status == "CONFIRMED"
    assert stale.decide("DIRECT", revision_cue=True)[0].contradiction_type == "TEMPORAL"


def test_no_cue_in_the_newer_paragraph_keeps_the_contradiction():
    plain_newer = build_document(
        "# C\n\nPublished: 2026-06-22\n\n## Rates\n\nThe fed funds rate will end 2026 at 3.75%.",
        doc_id="c",
    )
    provider = FakeProvider({VerifierChecks: lambda p: checks(
        newer_source_cites_development=True, older_source_predates_development=True)})
    tracer, step, manager = make_step(AgentName.VERIFIER)
    out = VerifierAgent().run(
        VerificationTask(finding=finding(), claims=RATES, documents=[DOC_A, plain_newer]),
        RunContext(provider=provider, settings=make_settings(), step=step),
    )
    manager.__exit__(None, None, None)
    assert out.verifier_status == "CONFIRMED"


def test_confirming_a_soft_candidate_takes_the_verifiers_type():
    decision, _ = checks(clash_type="DIRECT").decide("TEMPORAL")
    assert (decision.status, decision.contradiction_type) == ("CONFIRMED", "DIRECT")


# -- the second look ---------------------------------------------------------

LONG_A = build_document(
    "# A\n\nPublished: 2026-01-14\n\n## Rates\n\n"
    + "\n\n".join(f"Background paragraph {i}." for i in range(1, 6))
    + "\n\nFor end-2026 we see the fed funds rate finishing at 4.25%.\n\n"
    + "\n\n".join(f"More detail {i}." for i in range(1, 3))
    + "\n\nThis view assumes no cut in March.",
    doc_id="a",
)


def long_claims():
    index = next(p.paragraph_index for p in LONG_A.paragraphs if "4.25%" in p.text)
    return [
        Claim(claim_id="a1", doc_id="a", text="4.25%", quote="finishing at 4.25%",
              paragraph_index=index, subject="s", norm_value=4.25, norm_unit="percent"),
        Claim(claim_id="c1", doc_id="c", text="3.75%", quote="ending 2026 at 3.75%",
              paragraph_index=3, subject="s", norm_value=3.75, norm_unit="percent"),
    ]


def run_long(decide, documents=None, claims=None):
    provider = FakeProvider({VerifierChecks: decide})
    tracer, step, manager = make_step(AgentName.VERIFIER)
    out = VerifierAgent().run(
        VerificationTask(finding=finding("NUMERIC"), claims=claims or long_claims(),
                         documents=documents or [LONG_A, DOC_C]),
        RunContext(provider=provider, settings=make_settings(), step=step),
    )
    manager.__exit__(None, None, None)
    return out, provider, tracer.snapshot()[0]


def test_low_confidence_triggers_a_wider_second_look_that_can_change_the_ruling():
    def decide(prompt):
        if "## Second look" in prompt:
            assert "This view assumes no cut in March." in prompt
            return checks(different_conditions=True, confidence=0.9, reason="Conditional.")
        assert "This view assumes no cut in March." not in prompt
        return checks(confidence=0.55)

    out, provider, step = run_long(decide)
    assert len(provider.calls_for(VerifierChecks)) == 2
    assert out.verifier_status == "DOWNGRADED" and out.contradiction_type == "CONDITIONAL"
    assert len(out.verifier_trail) == 2
    assert out.verifier_trail[0].startswith("First look: leaning confirmed")
    assert "confidence (0.55)" in out.verifier_trail[0]
    assert "changed the ruling from confirmed" in out.verifier_trail[1]
    assert step.detail["context_requests"] == 1
    assert step.detail["rulings_changed"] == 1
    assert step.llm_calls == 2


def test_the_verifier_can_ask_for_context_even_when_confident():
    def decide(prompt):
        if "## Second look" in prompt:
            assert "whether A assumes a March cut" in prompt
            return checks(confidence=0.95)
        return checks(confidence=0.9, needs_more_context=True,
                      context_needed="whether A assumes a March cut")

    out, provider, step = run_long(decide)
    assert out.verifier_status == "CONFIRMED"
    assert "whether A assumes a March cut." in out.verifier_trail[0]
    assert "confirmed the first ruling" in out.verifier_trail[1]
    assert "rulings_changed" not in step.detail


def test_a_confident_first_look_is_final():
    out, provider, step = run_long(lambda prompt: checks(confidence=0.9))
    assert len(provider.calls_for(VerifierChecks)) == 1
    assert out.verifier_trail == []
    assert "context_requests" not in step.detail


def test_no_second_look_when_the_quotes_already_show_everything():
    """Short documents: a wider window would show nothing new."""
    short_a = build_document("For end-2026 we see the rate at 4.25%.", doc_id="a")
    short_c = build_document("We now see the rate ending 2026 at 3.75%.", doc_id="c")
    claims = [
        Claim(claim_id=cid, doc_id=doc, text=q, quote=q, paragraph_index=0, subject="s",
              norm_value=v, norm_unit="percent")
        for cid, doc, q, v in (("a1", "a", "at 4.25%", 4.25), ("c1", "c", "at 3.75%", 3.75))
    ]
    out, provider, _ = run_long(lambda p: checks(confidence=0.4),
                                documents=[short_a, short_c], claims=claims)
    assert len(provider.calls_for(VerifierChecks)) == 1
    assert out.verifier_status == "CONFIRMED" and out.verifier_trail == []


def test_a_failed_second_look_keeps_the_first_ruling():
    def decide(prompt):
        if "## Second look" in prompt:
            raise TimeoutError("slow")
        return checks(confidence=0.5)

    out, _, _ = run_long(decide)
    assert out.verifier_status == "CONFIRMED"
    assert "second look failed (TimeoutError)" in out.verifier_trail[1]


def test_an_old_event_in_the_newer_source_is_not_a_revision_cue():
    """Brightwater (May 2026): "cautious about inventory after the shortages of
    2021 and 2022" names events older than every source, so it cannot be why it
    differs from a January 2026 forecast, and must not unlock a TEMPORAL ruling."""
    older = build_document(
        "# H\n\nPublished: 2026-01-22\n\n## Autos\n\nAutomotive chip demand will recover in 2027.",
        doc_id="a",
    )
    newer = build_document(
        "# B\n\nPublished: 2026-05-12\n\n## Autos\n\nAutomotive demand will stay weak throughout "
        "2027, in our view. Car makers are cautious about inventory after the shortages of "
        "2021 and 2022.",
        doc_id="c",
    )
    claims = [claim("a1", "a", "Automotive chip demand will recover in 2027"),
              claim("c1", "c", "Automotive demand will stay weak throughout 2027")]
    assert revision_cues(task_for(claims, (older, newer))) == []


def test_a_recent_event_still_counts_as_a_revision_cue():
    newer = build_document(
        "# C\n\nPublished: 2026-06-22\n\n## Rates\n\nAfter the March 2026 cut the rate should end 2026 at 3.75%.",
        doc_id="c",
    )
    assert revision_cues(task_for(RATES, (DOC_A, newer)))


@pytest.mark.parametrize("sentence, cue", [
    ("This replaces our January projection of 4.25%.", True),
    ("Much of it was bought by domestic customers replacing imported chips.", False),
    ("We expect more scrap as utilities replace old cable.", False),
])
def test_only_a_replaced_view_is_a_revision_cue(sentence, cue):
    from backend.agents.verifier import _REVISION_CUE

    assert bool(_REVISION_CUE.search(sentence)) is cue
