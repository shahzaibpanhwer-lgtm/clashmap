"""Aligner agent tests, with hand-built embeddings so similarity is exact."""

import math

import numpy as np
import pytest

from backend.agents.aligner import AlignerAgent, AlignmentDecision
from backend.agents.base import RunContext
from backend.models.schemas import AgentName, Claim
from backend.tests.fakes import FakeProvider, make_settings, make_step


def unit(deg: float) -> list[float]:
    """A 2-D unit vector at ``deg`` degrees: cos(angle between) = similarity."""
    r = math.radians(deg)
    return [math.cos(r), math.sin(r), 0.0]


def claim(cid: str, doc: str, token: str, subject: str = "s") -> Claim:
    return Claim(
        claim_id=cid,
        doc_id=doc,
        text=f"claim {token}",
        quote=f"quote {token}",
        paragraph_index=0,
        subject=subject,
    )


def run(claims, vectors: dict[str, list[float]], decide=None, **settings):
    """Run the aligner; ``vectors`` maps a token in claim text to its vector."""

    def embed(text: str) -> list[float]:
        for token, vec in vectors.items():
            if f"claim {token}" in text:
                return vec
        raise AssertionError(f"no vector for {text!r}")

    def default_decide(prompt: str) -> AlignmentDecision:
        return AlignmentDecision(same_subject=True, subject="shared subject")

    provider = FakeProvider({AlignmentDecision: decide or default_decide}, embedder=embed)
    tracer, step, manager = make_step(AgentName.ALIGNER)
    groups = AlignerAgent().run(
        claims, RunContext(provider=provider, settings=make_settings(**settings), step=step)
    )
    manager.__exit__(None, None, None)
    return groups, provider, tracer.snapshot()[0]


def grouped(groups) -> list[set[str]]:
    return [set(g.claim_ids) for g in groups if len(g.claim_ids) > 1]


def assert_conserved(claims, groups):
    """Every claim lands in exactly one group: none lost, none duplicated."""
    seen = [cid for g in groups for cid in g.claim_ids]
    assert sorted(seen) == sorted(c.claim_id for c in claims)


def test_similar_claims_across_documents_are_grouped():
    claims = [claim("a1", "A", "price"), claim("b1", "B", "price2"), claim("a2", "A", "other")]
    groups, _, _ = run(claims, {"price": unit(0), "price2": unit(5), "other": unit(90)})
    assert grouped(groups) == [{"a1", "b1"}]
    assert_conserved(claims, groups)


def test_same_document_claims_are_never_paired():
    """Contradiction is ACROSS sources: two claims from one doc are not a pair."""
    claims = [claim("a1", "A", "x"), claim("a2", "A", "y")]
    groups, provider, step = run(claims, {"x": unit(0), "y": unit(1)})
    assert grouped(groups) == []
    assert step.detail["pairs_considered"] == 0
    assert provider.calls_for(AlignmentDecision) == []


def test_blocking_considers_far_fewer_pairs_than_blind_comparison():
    claims = [claim(f"{d}{i}", d, f"{d}{i}") for d in "ABC" for i in range(6)]
    # Six topics 50 degrees apart (cos 0.64, well under the 0.82 bar), one
    # claim per topic per document, each document's copy 2 degrees off.
    vectors = {
        f"{d}{i}": unit(i * 50 + offset)
        for d, offset in zip("ABC", (0, 2, 4))
        for i in range(6)
    }
    groups, _, step = run(claims, vectors)
    assert step.detail["pairs_if_blind"] == 153
    # Exactly the 3 cross-document pairs within each of the 6 topics.
    assert step.detail["pairs_considered"] == 18
    assert len(grouped(groups)) == 6
    assert_conserved(claims, groups)


def test_average_linkage_stops_chaining_through_a_middle_claim():
    """Regression: A~B and B~C clear the bar, A~C does not.

    Single linkage merges all three. That is exactly how mine-supply tonnages
    got pulled into the central-bank tonnage cluster on the real corpus.
    """
    claims = [claim("a", "A", "a"), claim("b", "B", "b"), claim("c", "C", "c")]
    # cos(a,b) = cos(b,c) = cos(25.8deg) = 0.90 ; cos(a,c) = cos(51.6deg) = 0.62
    groups, _, _ = run(claims, {"a": unit(0), "b": unit(25.8), "c": unit(51.6)})
    pairs = grouped(groups)
    assert {"a", "b", "c"} not in pairs
    assert len(pairs) == 1 and len(pairs[0]) == 2
    assert_conserved(claims, groups)


def test_threshold_is_respected():
    claims = [claim("a", "A", "a"), claim("b", "B", "b")]
    # cos(40deg) = 0.77, below 0.82
    groups, _, _ = run(claims, {"a": unit(0), "b": unit(40)})
    assert grouped(groups) == []


def test_model_subject_is_used_for_confirmed_group():
    claims = [claim("a", "A", "a"), claim("b", "B", "b")]
    groups, _, _ = run(
        claims,
        {"a": unit(0), "b": unit(3)},
        decide=lambda p: AlignmentDecision(same_subject=True, subject="  2027 Gold Price "),
    )
    group = next(g for g in groups if len(g.claim_ids) == 2)
    assert group.subject == "2027 gold price"
    assert group.confirmed_by_llm is True
    assert group.similarity == pytest.approx(math.cos(math.radians(3)), abs=1e-6)


def test_model_rejection_loses_no_claims():
    claims = [claim("a", "A", "a"), claim("b", "B", "b")]
    groups, _, step = run(
        claims,
        {"a": unit(0), "b": unit(3)},
        decide=lambda p: AlignmentDecision(same_subject=False, subject=""),
    )
    assert all(not g.confirmed_by_llm for g in groups)
    assert step.detail["groups_rejected"] == 1
    assert_conserved(claims, groups)


def test_excluded_claims_are_reclustered_not_scattered():
    """Two claims ejected from one group can still be a genuine pair."""
    claims = [
        claim("cb_a", "A", "cb_a"),
        claim("cb_c", "C", "cb_c"),
        claim("ms_a", "A", "ms_a"),
        claim("ms_b", "B", "ms_b"),
    ]
    vectors = {"cb_a": unit(0), "cb_c": unit(2), "ms_a": unit(8), "ms_b": unit(10)}

    def decide(prompt: str) -> AlignmentDecision:
        if "cb_a" in prompt and "ms_a" in prompt:
            return AlignmentDecision(
                same_subject=True,
                subject="central bank purchases",
                excluded_claim_ids=["ms_a", "ms_b"],
            )
        return AlignmentDecision(same_subject=True, subject="x")

    groups, _, _ = run(claims, vectors, decide=decide)
    pairs = grouped(groups)
    assert {"cb_a", "cb_c"} in pairs
    assert {"ms_a", "ms_b"} in pairs
    assert_conserved(claims, groups)


def test_over_eager_exclusion_cannot_destroy_a_group():
    claims = [claim("a", "A", "a"), claim("b", "B", "b")]
    groups, _, _ = run(
        claims,
        {"a": unit(0), "b": unit(3)},
        decide=lambda p: AlignmentDecision(
            same_subject=True, subject="s", excluded_claim_ids=["a"]
        ),
    )
    assert {"a", "b"} in grouped(groups)


def test_model_failure_keeps_claims_flowing():
    """Alignment is a filter, not a gate: an API error must not drop claims."""
    claims = [claim("a", "A", "a"), claim("b", "B", "b")]

    def boom(prompt: str):
        raise RuntimeError("model unavailable")

    groups, _, _ = run(claims, {"a": unit(0), "b": unit(3)}, decide=boom)
    assert_conserved(claims, groups)


def test_group_size_is_capped():
    claims = [claim(f"{d}{i}", d, f"{d}{i}") for i in range(4) for d in "ABC"]
    vectors = {f"{d}{i}": unit(i * 0.2 + j * 0.1) for i in range(4) for j, d in enumerate("ABC")}
    groups, _, _ = run(claims, vectors)
    assert max(len(g.claim_ids) for g in groups) <= AlignerAgent.MAX_GROUP
    assert_conserved(claims, groups)


def test_single_claim_is_a_singleton():
    claims = [claim("a", "A", "a")]
    groups, provider, _ = run(claims, {"a": unit(0)})
    assert [g.claim_ids for g in groups] == [["a"]]
    assert provider.embedded == []


def test_embeddings_are_requested_once_for_all_claims():
    claims = [claim("a", "A", "a"), claim("b", "B", "b")]
    _, provider, _ = run(claims, {"a": unit(0), "b": unit(3)})
    assert len(provider.embedded) == 2
    assert provider.embedded[0].startswith("s: claim a")


def test_rejected_group_is_not_re_asked_identically():
    """A group the model refused must not come straight back as the same ask."""
    claims = [claim("a", "A", "a"), claim("b", "B", "b")]
    groups, provider, _ = run(
        claims,
        {"a": unit(0), "b": unit(3)},
        decide=lambda p: AlignmentDecision(same_subject=False, subject=""),
    )
    assert len(provider.calls_for(AlignmentDecision)) == 1
    assert grouped(groups) == []


def test_every_multi_claim_group_is_model_confirmed():
    """Nothing reaches the judge on embedding similarity alone."""
    claims = [
        claim("cb_a", "A", "cb_a"),
        claim("cb_c", "C", "cb_c"),
        claim("ms_a", "A", "ms_a"),
        claim("ms_b", "B", "ms_b"),
    ]
    vectors = {"cb_a": unit(0), "cb_c": unit(2), "ms_a": unit(8), "ms_b": unit(10)}

    def decide(prompt: str) -> AlignmentDecision:
        if "cb_a" in prompt and "ms_a" in prompt:
            return AlignmentDecision(
                same_subject=True, subject="cb", excluded_claim_ids=["ms_a", "ms_b"]
            )
        return AlignmentDecision(same_subject=True, subject="mine supply")

    groups, _, step = run(claims, vectors, decide=decide)
    multi = [g for g in groups if len(g.claim_ids) > 1]
    assert multi and all(g.confirmed_by_llm for g in multi)
    assert step.detail["reclustered_rounds"] == 1


def test_without_any_embedding_model_claims_are_matched_by_their_words():
    """Every embedding quota spent: the run still groups claims about one thing."""

    def no_embeddings(text: str) -> list[float]:
        raise RuntimeError("429 RESOURCE_EXHAUSTED Embed content requests per day")

    claims = [
        Claim(claim_id="a1", doc_id="a", text="DRAM contract prices will keep rising through 2027",
              quote="q1", paragraph_index=0, subject="dram contract prices"),
        Claim(claim_id="b1", doc_id="b", text="DRAM contract prices will fall in 2027",
              quote="q2", paragraph_index=0, subject="dram contract prices"),
        Claim(claim_id="b2", doc_id="b", text="Smartphone shipments will grow in 2027",
              quote="q3", paragraph_index=1, subject="smartphone shipments"),
    ]
    provider = FakeProvider(
        {AlignmentDecision: lambda p: AlignmentDecision(same_subject=True, subject="dram prices")},
        embedder=no_embeddings,
    )
    tracer, step, manager = make_step(AgentName.ALIGNER)
    groups = AlignerAgent().run(claims, RunContext(provider=provider, settings=make_settings(), step=step))
    manager.__exit__(None, None, None)

    assert grouped(groups) == [{"a1", "b1"}]
    assert_conserved(claims, groups)
    assert "word overlap" in tracer.snapshot()[0].detail["embedding"]
