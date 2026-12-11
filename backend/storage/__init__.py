"""Storage backends. ``get_store`` picks one from ``STORAGE_BACKEND``: ``local``
(JSON files) or ``firestore`` (Firestore + Cloud Storage, for Cloud Run)."""

from __future__ import annotations

from backend.config import Settings, get_settings
from backend.storage.base import AnalysisStore, AnalysisSummary, InvalidId, check_id
from backend.storage.local import LocalStore

__all__ = ["AnalysisStore", "AnalysisSummary", "InvalidId", "LocalStore", "check_id", "get_store"]


def get_store(settings: Settings | None = None) -> AnalysisStore:
    settings = settings or get_settings()
    backend = settings.storage_backend.strip().lower()
    if backend == "local":
        return LocalStore(settings.local_storage_dir)
    if backend == "firestore":
        from backend.storage.firestore import connect  # noqa: PLC0415 - optional deps

        return connect(
            settings.gcp_project_id,
            settings.firestore_database,
            settings.firestore_collection,
            settings.gcs_bucket,
        )
    raise ValueError(
        f"unknown STORAGE_BACKEND {settings.storage_backend!r}: use 'local' or 'firestore'"
    )
