"""Firestore store tests, against an in-memory fake of the client.

The fake mirrors the parts of ``google.cloud.firestore`` the store uses, and
rejects any value Firestore itself could not store (an enum, a pydantic model),
so a serialization slip fails here rather than on Cloud Run.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest

from backend.ingest.parsers import build_document
from backend.models.schemas import AnalysisResult, AnalysisStatus, DocumentMeta, Finding
from backend.storage import InvalidId, get_store
from backend.storage import firestore as fs
from backend.tests.fakes import make_settings

_ALLOWED = (type(None), bool, int, float, str, bytes, datetime)


def _check(value, where="value"):
    if isinstance(value, dict):
        for k, v in value.items():
            assert isinstance(k, str), f"{where}: non-string key {k!r}"
            _check(v, f"{where}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _check(v, f"{where}[{i}]")
    else:
        assert type(value) in _ALLOWED, f"{where}: Firestore cannot store {type(value).__name__}"


class Snap:
    def __init__(self, data):
        self._data = data

    @property
    def exists(self):
        return self._data is not None

    def to_dict(self):
        return copy.deepcopy(self._data)


class Doc:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def set(self, data):
        _check(data, self.path)
        self.db.docs[self.path] = copy.deepcopy(data)
        self.db.writes.append(self.path)

    def get(self):
        self.db.reads.append(self.path)
        return Snap(self.db.docs.get(self.path))

    def collection(self, name):
        return Collection(self.db, f"{self.path}/{name}")


class Query:
    def __init__(self, coll, field, descending, n=None):
        self.coll, self.field, self.descending, self.n = coll, field, descending, n

    def limit(self, n):
        return Query(self.coll, self.field, self.descending, n)

    def stream(self):
        depth = self.coll.path.count("/") + 1
        rows = [
            (path, data) for path, data in self.coll.db.docs.items()
            if path.startswith(self.coll.path + "/") and path.count("/") == depth
        ]
        rows.sort(key=lambda r: r[1][self.field], reverse=self.descending)
        for path, _ in rows[: self.n]:
            self.coll.db.reads.append(path)
            yield Snap(self.coll.db.docs[path])


class Collection:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def document(self, doc_id):
        return Doc(self.db, f"{self.path}/{doc_id}")

    def order_by(self, field, direction="ASCENDING"):
        return Query(self, field, direction == "DESCENDING")


class FakeFirestore:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.reads: list[str] = []
        self.writes: list[str] = []

    def collection(self, name):
        return Collection(self, name)


class Blob:
    def __init__(self, bucket, path):
        self.bucket, self.path = bucket, path

    def upload_from_string(self, data, content_type=None):
        self.bucket.objects[self.path] = data if isinstance(data, bytes) else data.encode()

    def download_as_bytes(self):
        return self.bucket.objects[self.path]


class FakeBucket:
    def __init__(self):
        self.objects: dict[str, bytes] = {}

    def blob(self, path):
        return Blob(self, path)


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def db():
    return FakeFirestore()


@pytest.fixture
def bucket():
    return FakeBucket()


@pytest.fixture
def store(db, bucket, clock):
    return fs.FirestoreStore(db, bucket=bucket, clock=clock)


def result(aid="abc123", created=None, **kw):
    return AnalysisResult(
        analysis_id=aid,
        created_at=created or datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        **kw,
    )


def test_result_round_trips_and_the_summary_lists(store):
    r = result(
        status=AnalysisStatus.COMPLETE, topic="gold", mode="replay",
        documents=[DocumentMeta(doc_id="a", title="A", source_name="Aurum")],
        findings=[
            Finding(finding_id="f1", kind="CONTRADICTION", contradiction_type="NUMERIC",
                    verifier_status="CONFIRMED"),
            Finding(finding_id="f2", kind="CONTRADICTION", contradiction_type="TEMPORAL",
                    verifier_status="DOWNGRADED"),
        ],
    )
    store.save_result(r)
    assert store.get_result("abc123") == r
    [summary] = store.list_results()
    assert summary.status is AnalysisStatus.COMPLETE
    assert summary.mode == "replay"
    assert summary.sources == ["Aurum"]
    assert summary.counts["contradictions"] == 1 and summary.counts["explained"] == 1


def test_list_is_newest_first_and_never_reads_results(store, db):
    for i in range(3):
        store.save_result(result(f"a{i}", created=datetime(2026, 12, 1, 9, i, tzinfo=UTC)))
    db.reads.clear()
    assert [s.analysis_id for s in store.list_results(limit=2)] == ["a2", "a1"]
    assert all("/blobs/" not in path for path in db.reads)


def test_result_is_stored_compressed_beside_a_small_summary(store, db):
    store.save_result(result(status=AnalysisStatus.RUNNING))
    head = db.docs["analyses/abc123"]
    assert head["status"] == "RUNNING" and isinstance(head["created_at"], datetime)
    assert "gz" in db.docs["analyses/abc123/blobs/result"]


def test_documents_round_trip(store):
    docs = [build_document("# Title\n\nFirst paragraph.\n\nSecond one.", doc_id="a", source_name="Aurum")]
    store.save_documents("abc123", docs)
    assert store.get_documents("abc123") == docs
    assert store.get_documents("other") is None
    assert store.get_result("other") is None


def test_oversized_payload_goes_to_cloud_storage(store, bucket, db, monkeypatch):
    monkeypatch.setattr(fs, "INLINE_LIMIT", 10)
    r = result(status=AnalysisStatus.COMPLETE, executive_summary="x" * 500)
    store.save_result(r)
    assert db.docs["analyses/abc123/blobs/result"] == {"gcs": "analyses/abc123/result.json.gz"}
    assert "analyses/abc123/result.json.gz" in bucket.objects
    assert store.get_result("abc123") == r


def test_oversized_payload_without_a_bucket_says_what_to_set(db, clock, monkeypatch):
    monkeypatch.setattr(fs, "INLINE_LIMIT", 10)
    store = fs.FirestoreStore(db, bucket=None, clock=clock)
    with pytest.raises(ValueError, match="GCS_BUCKET"):
        store.save_result(result(executive_summary="x" * 500))


def test_uploads_go_to_the_bucket_with_a_safe_name(store, bucket):
    store.save_upload("abc123", "../../evil report.pdf", b"%PDF")
    assert bucket.objects == {"analyses/abc123/uploads/evil_report.pdf": b"%PDF"}


def test_uploads_without_a_bucket_are_skipped(db, clock):
    fs.FirestoreStore(db, bucket=None, clock=clock).save_upload("abc123", "a.pdf", b"x")


def test_a_run_without_a_heartbeat_for_the_lease_is_failed(store, clock):
    store.save_result(result(status=AnalysisStatus.RUNNING))
    clock.now += timedelta(minutes=5)
    assert store.get_result("abc123").status is AnalysisStatus.RUNNING

    clock.now += timedelta(minutes=20)
    assert store.list_results()[0].status is AnalysisStatus.FAILED
    failed = store.get_result("abc123")
    assert failed.status is AnalysisStatus.FAILED and failed.error == fs.INTERRUPTED
    # stored, so every instance now agrees
    clock.now += timedelta(minutes=1)
    assert store.list_results()[0].status is AnalysisStatus.FAILED


def test_each_save_renews_the_lease(store, clock):
    store.save_result(result(status=AnalysisStatus.RUNNING))
    for _ in range(4):
        clock.now += timedelta(minutes=10)
        store.save_result(result(status=AnalysisStatus.RUNNING))
    assert store.get_result("abc123").status is AnalysisStatus.RUNNING


def test_finished_runs_never_expire(store, clock):
    store.save_result(result(status=AnalysisStatus.COMPLETE))
    clock.now += timedelta(days=30)
    assert store.get_result("abc123").status is AnalysisStatus.COMPLETE


def test_ids_are_checked(store):
    with pytest.raises(InvalidId):
        store.get_result("../etc")
    with pytest.raises(InvalidId):
        store.save_upload("a/b", "x.pdf", b"")


def test_get_store_builds_firestore_from_settings(monkeypatch):
    seen = {}

    def connect(project, database, collection, bucket):
        seen.update(project=project, database=database, collection=collection, bucket=bucket)
        return "store"

    monkeypatch.setattr(fs, "connect", connect)
    settings = make_settings(STORAGE_BACKEND="firestore", GCP_PROJECT_ID="demo",
                             GCS_BUCKET="demo-uploads", FIRESTORE_COLLECTION="runs")
    assert get_store(settings) == "store"
    assert seen == {"project": "demo", "database": "(default)", "collection": "runs",
                    "bucket": "demo-uploads"}
