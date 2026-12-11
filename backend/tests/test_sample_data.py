"""Tests for the bundled corpus and the PS-04 adapter.

The official dataset is not in hand, so ``load_ps04`` has to cope with several
plausible shapes. These tests pin that contract down now, so swapping in the
real file is a small, verifiable change rather than a rewrite under time
pressure on event day.
"""

import json

import pytest

from backend.ingest import sample_data
from backend.ingest.sample_data import (
    SampleNotFound,
    available_topics,
    load_answer_key,
    load_gold_corpus,
    load_ps04,
    load_sample,
)


def test_gold_corpus_loads_three_documents():
    docs = load_gold_corpus()
    assert [d.meta.doc_id for d in docs] == [
        "gold_2027_a",
        "gold_2027_b",
        "gold_2027_c",
    ]
    for doc in docs:
        assert doc.paragraphs
        assert doc.meta.published
        assert doc.meta.source_name


def test_gold_corpus_published_dates_are_ordered():
    """TEMPORAL reasoning depends on knowing which source is newer."""
    docs = load_gold_corpus()
    assert [d.meta.published for d in docs] == [
        "2026-01-14",
        "2026-03-03",
        "2026-06-22",
    ]


def test_load_sample_defaults_to_gold():
    assert len(load_sample()) == 3


def test_available_topics_includes_gold():
    assert "gold_2027" in available_topics()


def test_missing_ps04_raises_helpful_error():
    with pytest.raises(SampleNotFound, match="not bundled yet"):
        load_ps04()


# -- PS-04 shape tolerance -------------------------------------------------


def _write_ps04(monkeypatch, tmp_path, payload):
    (tmp_path / sample_data.PS04_FILENAME).write_text(json.dumps(payload))
    monkeypatch.setattr(sample_data, "FIXTURES_DIR", tmp_path)


SHAPES = {
    "topics_container": {
        "topics": [
            {
                "topic": "Gold Outlook",
                "transcripts": [
                    {"advisor": "A", "transcript": "Gold rises in 2027."},
                    {"advisor": "B", "transcript": "Gold falls in 2027."},
                ],
            }
        ]
    },
    "topic_keyed_mapping": {
        "Gold Outlook": [
            {"advisor": "A", "text": "Gold rises in 2027."},
            {"advisor": "B", "text": "Gold falls in 2027."},
        ]
    },
    "flat_list": [
        {"topic": "Gold Outlook", "advisor": "A", "content": "Gold rises in 2027."},
        {"topic": "Gold Outlook", "advisor": "B", "content": "Gold falls in 2027."},
    ],
}


@pytest.mark.parametrize("shape_name", sorted(SHAPES))
def test_ps04_adapter_handles_plausible_shapes(monkeypatch, tmp_path, shape_name):
    _write_ps04(monkeypatch, tmp_path, SHAPES[shape_name])
    groups = load_ps04()
    assert len(groups) == 1
    docs = next(iter(groups.values()))
    assert len(docs) == 2
    assert "Gold rises in 2027." in docs[0].text
    assert "Gold falls in 2027." in docs[1].text
    assert docs[0].meta.source_name == "A"


def test_ps04_folds_in_key_points_and_sentiment(monkeypatch, tmp_path):
    """Key points are claims too, so the extractor must see them."""
    _write_ps04(
        monkeypatch,
        tmp_path,
        {
            "topics": [
                {
                    "topic": "Gold",
                    "transcripts": [
                        {
                            "advisor": "A",
                            "transcript": "Body of the call.",
                            "key_points": ["Rates fall", "Gold rallies"],
                            "sentiment": "bullish",
                        }
                    ],
                }
            ]
        },
    )
    doc = next(iter(load_ps04().values()))[0]
    assert "Body of the call." in doc.text
    assert "Rates fall" in doc.text
    assert "Gold rallies" in doc.text
    assert "bullish" in doc.text


def test_ps04_topic_filter(monkeypatch, tmp_path):
    _write_ps04(
        monkeypatch,
        tmp_path,
        {
            "topics": [
                {"topic": "Gold", "transcripts": [{"text": "a"}]},
                {"topic": "Oil", "transcripts": [{"text": "b"}]},
            ]
        },
    )
    assert set(load_ps04()) == {"gold", "oil"}
    assert set(load_ps04("Oil")) == {"oil"}
    with pytest.raises(SampleNotFound, match="not in"):
        load_ps04("Copper")


def test_ps04_available_topics_survives_malformed_file(monkeypatch, tmp_path):
    """A broken sample file must not take the API down."""
    (tmp_path / sample_data.PS04_FILENAME).write_text("{not json")
    monkeypatch.setattr(sample_data, "FIXTURES_DIR", tmp_path)
    assert available_topics() == list(sample_data.SUITES)


# -- answer key integrity --------------------------------------------------


def test_answer_key_phrases_all_appear_in_their_documents():
    """The eval is worthless if its match phrases drift from the corpus."""
    key = load_answer_key()
    bodies = {d.meta.doc_id: d.text for d in load_gold_corpus()}
    for finding in key["expected_findings"]:
        for doc_id, phrases in finding["match_phrases"].items():
            assert doc_id in bodies, f"{finding['gt_id']}: unknown doc {doc_id}"
            for phrase in phrases:
                assert phrase in bodies[doc_id], (
                    f"{finding['gt_id']}: {phrase!r} missing from {doc_id}"
                )


def test_answer_key_counts_match_its_entries():
    key = load_answer_key()
    entries = key["expected_findings"]
    counts = key["summary_counts"]

    true_contradictions = [
        e for e in entries if e.get("is_true_contradiction") is True
    ]
    traps = [
        e
        for e in entries
        if not e.get("is_true_contradiction")
        and (e["kind"] == "CONTRADICTION" or e.get("must_not_be_contradiction"))
    ]
    assert len(true_contradictions) == counts["true_contradictions"]
    assert len(traps) == counts["traps"]
    assert len([e for e in entries if e["kind"] == "UNIQUE"]) == counts["unique"]


def test_answer_key_covers_every_contradiction_type():
    """All four taxonomy types must be exercised by the corpus."""
    key = load_answer_key()
    types = {
        e["contradiction_type"]
        for e in key["expected_findings"]
        if e["contradiction_type"]
    }
    assert types == {"DIRECT", "NUMERIC", "TEMPORAL", "CONDITIONAL"}


def test_every_true_contradiction_expects_confirmation():
    key = load_answer_key()
    for entry in key["expected_findings"]:
        if entry.get("is_true_contradiction"):
            assert entry["accept_verifier_status"] == ["CONFIRMED"]


def test_every_trap_expects_rejection_or_downgrade():
    """Traps are the verifier's reason to exist; none may be CONFIRMED."""
    key = load_answer_key()
    for entry in key["expected_findings"]:
        if entry.get("trap_class"):
            assert "CONFIRMED" not in entry["accept_verifier_status"]
            assert set(entry["accept_verifier_status"]) <= {
                "REJECTED",
                "DOWNGRADED",
                "NOT_CHECKED",
            }


# -- labelled suites --------------------------------------------------------


@pytest.mark.parametrize("suite", list(sample_data.SUITES))
def test_every_suite_key_phrase_appears_in_its_document(suite):
    from backend.ingest.chunker import fold

    documents, key = sample_data.load_suite(suite)
    bodies = {d.meta.doc_id: fold(d.text) for d in documents}
    assert [d.meta.doc_id for d in documents] == [e["doc_id"] for e in key["documents"]]
    for finding in key["expected_findings"]:
        for doc_id, phrases in finding["match_phrases"].items():
            assert any(fold(p) in bodies[doc_id] for p in phrases), (suite, finding["gt_id"])
        if finding["kind"] == "UNIQUE":
            others = set(bodies) - set(finding["match_phrases"])
            for phrase in next(iter(finding["match_phrases"].values())):
                assert not any(fold(phrase) in bodies[o] for o in others), (suite, phrase)


def test_unknown_suite_is_reported():
    with pytest.raises(SampleNotFound, match="no labelled suite"):
        sample_data.load_suite("nickel_2030")
