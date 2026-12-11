"""Local filesystem store: one directory per analysis under ``LOCAL_STORAGE_DIR``.

    .data/analyses/<id>/result.json      updated after every pipeline stage
    .data/analyses/<id>/summary.json     for listing without loading results
    .data/analyses/<id>/documents.json   parsed documents (evidence view)
    .data/analyses/<id>/uploads/<name>   the files as uploaded

Writes go to a temp file and are renamed into place, so a reader polling for
progress never sees a half-written result. On Windows a file that another
request has open cannot be replaced or opened for that instant
(PermissionError), so both sides retry briefly instead of failing the run.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, TypeVar

from pydantic import TypeAdapter

from backend.models.schemas import AnalysisResult, IngestedDocument
from backend.storage.base import AnalysisStore, AnalysisSummary, check_id

_DOCUMENTS = TypeAdapter(list[IngestedDocument])
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_T = TypeVar("_T")

#: How long to keep retrying a file another request holds open (Windows only).
_BUSY_TRIES = 40
_BUSY_WAIT_SECONDS = 0.025


def _while_busy(action: Callable[[], _T]) -> _T:
    """Run ``action``, retrying while Windows reports the file as in use."""
    for attempt in range(_BUSY_TRIES):
        try:
            return action()
        except PermissionError:
            if attempt == _BUSY_TRIES - 1:
                raise
            time.sleep(_BUSY_WAIT_SECONDS)
    raise AssertionError("unreachable")


def _read_text(path: Path) -> str:
    return _while_busy(lambda: path.read_text(encoding="utf-8"))


def safe_filename(name: str) -> str:
    """Basename only, conservative characters, never empty or hidden."""
    base = Path(name.replace("\\", "/")).name
    cleaned = _UNSAFE.sub("_", base).strip("._") or "upload"
    return cleaned[:120]


class LocalStore(AnalysisStore):
    name = "local"

    def __init__(self, root: Path) -> None:
        self.root = Path(root) / "analyses"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    # -- paths ---------------------------------------------------------------

    def _dir(self, analysis_id: str) -> Path:
        return self.root / check_id(analysis_id, "analysis id")

    def _write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            _while_busy(lambda: os.replace(tmp, path))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    # -- results -------------------------------------------------------------

    def save_result(self, result: AnalysisResult) -> None:
        folder = self._dir(result.analysis_id)
        with self._lock:
            self._write(folder / "result.json", result.model_dump_json())
            self._write(
                folder / "summary.json", AnalysisSummary.of(result).model_dump_json()
            )

    def get_result(self, analysis_id: str) -> AnalysisResult | None:
        path = self._dir(analysis_id) / "result.json"
        if not path.exists():
            return None
        return AnalysisResult.model_validate_json(_read_text(path))

    def list_results(self, limit: int = 50) -> list[AnalysisSummary]:
        summaries = []
        for path in self.root.glob("*/summary.json"):
            try:
                summaries.append(
                    AnalysisSummary.model_validate_json(_read_text(path))
                )
            except (OSError, ValueError):
                continue  # a corrupt entry must not break the listing
        summaries.sort(key=lambda s: s.created_at, reverse=True)
        return summaries[:limit]

    # -- documents and uploads ----------------------------------------------

    def save_documents(self, analysis_id: str, documents: list[IngestedDocument]) -> None:
        payload = json.dumps([d.model_dump(mode="json") for d in documents])
        self._write(self._dir(analysis_id) / "documents.json", payload)

    def get_documents(self, analysis_id: str) -> list[IngestedDocument] | None:
        path = self._dir(analysis_id) / "documents.json"
        if not path.exists():
            return None
        return _DOCUMENTS.validate_json(_while_busy(path.read_bytes))

    def save_upload(self, analysis_id: str, filename: str, data: bytes) -> None:
        path = self._dir(analysis_id) / "uploads" / safe_filename(filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
