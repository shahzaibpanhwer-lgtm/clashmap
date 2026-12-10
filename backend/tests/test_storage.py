"""Local store tests."""

from datetime import datetime, timedelta, timezone

import pytest

from backend.ingest.parsers import build_document
from backend.models.schemas import AnalysisResult, AnalysisStatus, DocumentMeta, Finding
from backend.storage import InvalidId, LocalStore, get_store
from backend.storage.local import safe_filename
from backend.tests.fakes import make_settings


@pytest.fixture
def store(tmp_path):
    return LocalStore(tmp_path)


def result(aid="abc123", **kw):
    return AnalysisResult(analysis_id=aid, **kw)


def test_result_round_trips(store):
    r = result(status=AnalysisStatus.COMPLETE, topic="gold",
               documents=[DocumentMeta(doc_id="a", title="A", source_name="Aurum")],
               findings=[Finding(finding_id="f1", kind="CONTRADICTION",
                                 contradiction_type="NUMERIC", verifier_status="CONFIRMED")])
    store.save_result(r)
    assert store.get_result("abc123") == r


def test_saving_again_replaces_and_leaves_no_temp_files(store, tmp_path):
    store.save_result(result(status=AnalysisStatus.RUNNING))
    store.save_result(result(status=AnalysisStatus.COMPLETE))
    assert store.get_result("abc123").status is AnalysisStatus.COMPLETE
    assert not list((tmp_path / "analyses" / "abc123").glob(".tmp-*"))


def test_missing_result_is_none(store):
    assert store.get_result("nothere") is None
    assert store.get_documents("nothere") is None


def test_listing_is_newest_first_with_counts(store):
    now = datetime.now(timezone.utc)
    store.save_result(result("old", created_at=now - timedelta(hours=1)))
    store.save_result(result("new", created_at=now, findings=[
        Finding(finding_id="f1", kind="CONTRADICTION", verifier_status="CONFIRMED"),
        Finding(finding_id="f2", kind="CONTRADICTION", verifier_status="REJECTED"),
        Finding(finding_id="f3", kind="CONSENSUS"),
    ]))
    listed = store.list_results()
    assert [s.analysis_id for s in listed] == ["new", "old"]
    assert listed[0].counts["contradictions"] == 1
    assert listed[0].counts["rejected"] == 1
    assert listed[0].counts["consensus"] == 1


def test_a_corrupt_entry_does_not_break_the_listing(store, tmp_path):
    store.save_result(result("good"))
    bad = tmp_path / "analyses" / "bad"
    bad.mkdir()
    (bad / "summary.json").write_text("{not json")
    assert [s.analysis_id for s in store.list_results()] == ["good"]


def test_documents_round_trip_with_paragraph_offsets(store):
    doc = build_document("# T\n\nFirst para.\n\nSecond para.", doc_id="a")
    store.save_documents("abc123", [doc])
    (loaded,) = store.get_documents("abc123")
    assert loaded == doc
    p = loaded.paragraphs[-1]
    assert loaded.text[p.char_start:p.char_end] == p.text


@pytest.mark.parametrize("bad", ["../etc", "a/b", "", "x" * 65, "a b", ".."])
def test_ids_that_could_escape_the_root_are_refused(store, bad):
    with pytest.raises(InvalidId):
        store.get_result(bad)


def test_uploads_are_saved_under_a_safe_name(store, tmp_path):
    store.save_upload("abc123", "../../evil report (v2).pdf", b"%PDF")
    saved = list((tmp_path / "analyses" / "abc123" / "uploads").iterdir())
    assert [p.name for p in saved] == ["evil_report_v2_.pdf"]


@pytest.mark.parametrize(
    "raw, safe",
    [("report.pdf", "report.pdf"), ("C:\\docs\\a b.md", "a_b.md"), ("...", "upload"),
     (".env", "env")],
)
def test_safe_filename(raw, safe):
    assert safe_filename(raw) == safe


def test_get_store_picks_local_and_refuses_unknown(tmp_path):
    assert isinstance(get_store(make_settings(LOCAL_STORAGE_DIR=str(tmp_path))), LocalStore)
    with pytest.raises(NotImplementedError):
        get_store(make_settings(STORAGE_BACKEND="firestore"))
    with pytest.raises(ValueError):
        get_store(make_settings(STORAGE_BACKEND="s3"))
