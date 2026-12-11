"""Firestore + Cloud Storage store, for running on Cloud Run.

Layout (collection ``FIRESTORE_COLLECTION``, default ``analyses``):

    analyses/{id}                  summary fields only: what the list view needs,
                                   plus ``updated_at`` (the run's heartbeat)
    analyses/{id}/blobs/result     the full result, zlib-compressed JSON
    analyses/{id}/blobs/documents  parsed documents, zlib-compressed JSON

Splitting keeps listing cheap (a list reads summaries, never results) and keeps
every document far below Firestore's 1 MiB limit: a result compresses ~6x. A
payload that is still too large after compression goes to Cloud Storage and the
blob document points at it. Raw uploads always go to Cloud Storage
(``GCS_BUCKET``); without a bucket they are not kept, and the analysis still runs.

Several Cloud Run instances can share one database, so "this run was cut off"
cannot be decided at startup as the local store does. Instead every save is a
heartbeat: a run still PENDING or RUNNING whose last save is older than the
lease is reported, and stored, as FAILED.
"""

from __future__ import annotations

import logging
import zlib
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

from pydantic import TypeAdapter

from backend.models.schemas import AnalysisResult, AnalysisStatus, IngestedDocument
from backend.storage.base import AnalysisStore, AnalysisSummary, check_id
from backend.storage.local import safe_filename

logger = logging.getLogger(__name__)

_DOCUMENTS = TypeAdapter(list[IngestedDocument])
# Firestore's limit is 1 MiB per document; leave room for field names and metadata.
INLINE_LIMIT = 900_000
INTERRUPTED = "Interrupted: the server running this analysis stopped before it finished."


def _pack(text: str) -> bytes:
    return zlib.compress(text.encode("utf-8"), level=6)


def _unpack(data: bytes) -> str:
    return zlib.decompress(data).decode("utf-8")


def _utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    return datetime.fromisoformat(str(value))


class FirestoreStore(AnalysisStore):
    name = "firestore"

    def __init__(
        self,
        client: Any,
        *,
        collection: str = "analyses",
        bucket: Any | None = None,
        lease: timedelta = timedelta(minutes=15),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``client`` is a ``google.cloud.firestore.Client``; ``bucket`` an
        optional ``google.cloud.storage.Bucket``. Both are injected so tests can
        use fakes and so this module imports without the GCP libraries."""
        self.db = client
        self.collection = collection
        self.bucket = bucket
        self.lease = lease
        self.clock = clock

    # -- references -----------------------------------------------------------

    def _ref(self, analysis_id: str):
        return self.db.collection(self.collection).document(check_id(analysis_id, "analysis id"))

    def _blob_ref(self, analysis_id: str, name: str):
        return self._ref(analysis_id).collection("blobs").document(name)

    def _object(self, analysis_id: str, name: str) -> str:
        return f"{self.collection}/{analysis_id}/{name}"

    # -- large payloads ---------------------------------------------------------

    def _put(self, analysis_id: str, name: str, text: str) -> None:
        packed = _pack(text)
        if len(packed) <= INLINE_LIMIT:
            self._blob_ref(analysis_id, name).set({"gz": packed})
            return
        if self.bucket is None:
            raise ValueError(
                f"{name} for {analysis_id} is {len(packed):,} bytes compressed, above "
                "Firestore's document limit; set GCS_BUCKET to store large analyses"
            )
        path = self._object(analysis_id, f"{name}.json.gz")
        self.bucket.blob(path).upload_from_string(packed, content_type="application/gzip")
        self._blob_ref(analysis_id, name).set({"gcs": path})

    def _get(self, analysis_id: str, name: str) -> str | None:
        snap = self._blob_ref(analysis_id, name).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        if "gz" in data:
            return _unpack(data["gz"])
        if "gcs" in data and self.bucket is not None:
            return _unpack(self.bucket.blob(data["gcs"]).download_as_bytes())
        return None

    # -- results ----------------------------------------------------------------

    def save_result(self, result: AnalysisResult) -> None:
        # Blob first, summary second: a reader that sees the new summary can
        # always load a result at least as new.
        self._put(result.analysis_id, "result", result.model_dump_json())
        head = AnalysisSummary.of(result)
        summary = head.model_dump(mode="json")  # enums as plain strings
        # Timestamps stay native, so Firestore orders them as times, not text.
        summary["created_at"] = head.created_at
        summary["completed_at"] = head.completed_at
        summary["updated_at"] = self.clock()
        self._ref(result.analysis_id).set(summary)

    def _stale(self, status: AnalysisStatus, updated_at: Any) -> bool:
        if status not in (AnalysisStatus.PENDING, AnalysisStatus.RUNNING):
            return False
        seen = _utc(updated_at)
        return seen is not None and self.clock() - seen > self.lease

    def _expire(self, result: AnalysisResult) -> AnalysisResult:
        failed = result.model_copy(
            update={"status": AnalysisStatus.FAILED, "error": result.error or INTERRUPTED,
                    "completed_at": self.clock()}
        )
        try:
            self.save_result(failed)
        except Exception:  # noqa: BLE001 - reporting it failed matters more than storing it
            logger.exception("could not mark %s as interrupted", result.analysis_id)
        return failed

    def get_result(self, analysis_id: str) -> AnalysisResult | None:
        text = self._get(analysis_id, "result")
        if text is None:
            return None
        result = AnalysisResult.model_validate_json(text)
        head = self._ref(analysis_id).get()
        if head.exists and self._stale(result.status, (head.to_dict() or {}).get("updated_at")):
            return self._expire(result)
        return result

    def list_results(self, limit: int = 50) -> list[AnalysisSummary]:
        query = (
            self.db.collection(self.collection)
            .order_by("created_at", direction="DESCENDING")
            .limit(limit)
        )
        summaries = []
        for snap in query.stream():
            data = snap.to_dict() or {}
            try:
                summary = AnalysisSummary.model_validate(data)
            except ValueError:
                continue  # a malformed entry must not break the listing
            if self._stale(summary.status, data.get("updated_at")):
                summary = summary.model_copy(update={"status": AnalysisStatus.FAILED})
            summaries.append(summary)
        return summaries

    # -- documents and uploads --------------------------------------------------

    def save_documents(self, analysis_id: str, documents: list[IngestedDocument]) -> None:
        self._put(analysis_id, "documents", _DOCUMENTS.dump_json(documents).decode("utf-8"))

    def get_documents(self, analysis_id: str) -> list[IngestedDocument] | None:
        text = self._get(analysis_id, "documents")
        return None if text is None else _DOCUMENTS.validate_json(text)

    def save_upload(self, analysis_id: str, filename: str, data: bytes) -> None:
        if self.bucket is None:
            logger.info("no GCS_BUCKET: upload %s for %s not kept", filename, analysis_id)
            return
        path = self._object(check_id(analysis_id, "analysis id"), f"uploads/{safe_filename(filename)}")
        self.bucket.blob(path).upload_from_string(data)


def connect(project: str, database: str, collection: str, bucket_name: str) -> FirestoreStore:
    """Build a store from settings, using Application Default Credentials
    (the Cloud Run service account in production, ``gcloud auth
    application-default login`` on a laptop)."""
    try:
        from google.cloud import firestore, storage  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise RuntimeError(
            "STORAGE_BACKEND=firestore needs the GCP extras: pip install -e '.[gcp]'"
        ) from exc
    client = firestore.Client(project=project or None, database=database or "(default)")
    bucket = storage.Client(project=project or None).bucket(bucket_name) if bucket_name else None
    return FirestoreStore(client, collection=collection, bucket=bucket)
