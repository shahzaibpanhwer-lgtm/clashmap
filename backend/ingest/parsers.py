"""Turning uploaded files into ``IngestedDocument``s.

Supports PDF, TXT, MD and JSON. JSON is handled permissively on purpose: the
official PS-04 dataset is not in our hands yet, so the loader sniffs for the
usual field names rather than assuming one shape. See ``sample_data.py`` for
the adapter seam where the real file plugs in.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

from backend.ingest.chunker import normalize_text, split_paragraphs
from backend.models.schemas import DocumentMeta, IngestedDocument

SUPPORTED_SUFFIXES = {".pdf", ".txt", ".md", ".markdown", ".json", ".text"}

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".text": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".json": "application/json",
}

#: Keys that plausibly hold the body text of a record.
_TEXT_KEYS = (
    "text", "content", "transcript", "body", "summary", "notes",
    "commentary", "description", "message",
)
_TITLE_KEYS = ("title", "name", "headline", "subject", "topic", "advisor", "analyst")
_SOURCE_KEYS = ("source", "source_name", "firm", "publisher", "author", "advisor")
_DATE_KEYS = ("published", "date", "published_at", "created_at", "timestamp", "as_of")

_DATE_LINE = re.compile(
    r"^\s*(?:\*\*)?(?:published|date|as of)(?:\*\*)?\s*[:\-]\s*(?P<value>.+?)\s*(?:\*\*)?\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_MD_H1 = re.compile(r"^\s*#\s+(?P<value>.+?)\s*$", re.MULTILINE)
_MD_BOLD_LINE = re.compile(r"^\s*\*\*(?P<value>[^*]+)\*\*\s*$", re.MULTILINE)


class UnsupportedDocument(ValueError):
    """Raised for a file type we cannot read."""


# --------------------------------------------------------------------------
# Public entry points
# --------------------------------------------------------------------------


def parse_file(path: str | Path, *, doc_id: str | None = None) -> IngestedDocument:
    path = Path(path)
    return parse_bytes(
        path.read_bytes(), filename=path.name, doc_id=doc_id or path.stem
    )


def parse_bytes(
    data: bytes, *, filename: str, doc_id: str | None = None
) -> IngestedDocument:
    """Parse raw bytes of a supported document into paragraphs."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise UnsupportedDocument(
            f"{filename}: unsupported type '{suffix}'. "
            f"Supported: {', '.join(sorted(SUPPORTED_SUFFIXES))}"
        )

    doc_id = doc_id or Path(filename).stem
    if suffix == ".pdf":
        text, extra = _read_pdf(data), {}
    elif suffix == ".json":
        text, extra = _read_json(data)
    else:
        text, extra = data.decode("utf-8", errors="replace"), {}

    return build_document(
        text,
        doc_id=doc_id,
        filename=filename,
        media_type=MEDIA_TYPES.get(suffix),
        **extra,
    )


def build_document(
    raw_text: str,
    *,
    doc_id: str,
    title: str | None = None,
    source_name: str | None = None,
    published: str | None = None,
    filename: str | None = None,
    media_type: str | None = None,
) -> IngestedDocument:
    """Normalize text, split paragraphs, and infer any missing metadata."""
    text = normalize_text(raw_text)
    paragraphs = split_paragraphs(text)

    meta = DocumentMeta(
        doc_id=doc_id,
        title=title or _infer_title(text) or (filename or doc_id),
        source_name=source_name or _infer_source(text),
        published=published or _infer_published(text),
        filename=filename,
        media_type=media_type,
        char_count=len(text),
        paragraph_count=len(paragraphs),
    )
    return IngestedDocument(meta=meta, text=text, paragraphs=paragraphs)


# --------------------------------------------------------------------------
# Format readers
# --------------------------------------------------------------------------


def _read_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise UnsupportedDocument("pypdf is required to read PDFs") from exc

    reader = PdfReader(io.BytesIO(data))
    pages = [_pdf_page_text(page) for page in reader.pages]
    text = "\n\n".join(p for p in pages if p)
    if not text.strip():
        raise UnsupportedDocument(
            "No extractable text in PDF (it may be scanned; OCR is out of scope "
            "for the MVP)."
        )
    return text


#: Two or more text runs on one line separated by a wide gap: side-by-side
#: columns or a table, which layout mode would interleave.
_WIDE_GAP = re.compile(r"\S {4,}\S")


def _pdf_page_text(page: Any) -> str:
    """One page's text, with blank lines between paragraphs where possible.

    pypdf's default extraction returns a page as hard-wrapped lines with no
    blank lines, so the whole page would become a single "paragraph" and every
    claim would cite paragraph 0. Layout mode keeps the vertical gaps between
    paragraphs, but on multi-column pages it puts both columns on one line;
    those pages (and pages layout mode cannot read) keep the default
    extraction, which follows the content order.
    """
    plain = (page.extract_text() or "").strip()
    try:
        layout = page.extract_text(extraction_mode="layout") or ""
    except Exception:  # pragma: no cover - malformed pages; plain text still works
        return plain

    lines = [line.strip() for line in layout.split("\n")]
    filled = [line for line in lines if line]
    if not filled or sum(bool(_WIDE_GAP.search(line)) for line in filled) > len(filled) * 0.2:
        return plain
    # Layout mode pads with spaces to mimic positions; one space is enough.
    text = "\n".join(re.sub(r" {2,}", " ", line) for line in lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _read_json(data: bytes) -> tuple[str, dict[str, Any]]:
    """Read a JSON document, sniffing for body text and metadata."""
    try:
        payload = json.loads(data.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise UnsupportedDocument(f"Invalid JSON: {exc}") from exc

    if isinstance(payload, str):
        return payload, {}

    if isinstance(payload, list):
        parts = [_record_text(r) for r in payload]
        return "\n\n".join(p for p in parts if p), {}

    if isinstance(payload, dict):
        extra: dict[str, Any] = {}
        for key in _TITLE_KEYS:
            if isinstance(payload.get(key), str):
                extra["title"] = payload[key]
                break
        for key in _SOURCE_KEYS:
            if isinstance(payload.get(key), str):
                extra["source_name"] = payload[key]
                break
        for key in _DATE_KEYS:
            if isinstance(payload.get(key), (str, int)):
                extra["published"] = str(payload[key])
                break
        return _record_text(payload), extra

    raise UnsupportedDocument("Unrecognized JSON structure")


def _record_text(record: Any) -> str:
    """Pull body text out of one JSON record, whatever it is called."""
    if isinstance(record, str):
        return record
    if not isinstance(record, dict):
        return ""

    for key in _TEXT_KEYS:
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value
        if isinstance(value, list):
            joined = "\n\n".join(str(v) for v in value if v)
            if joined.strip():
                return joined

    # Nothing obvious: stitch together every string-ish field so we degrade
    # into something readable rather than failing outright.
    chunks: list[str] = []
    for key, value in record.items():
        if key in _DATE_KEYS:
            continue
        if isinstance(value, str) and len(value.split()) > 3:
            chunks.append(value)
        elif isinstance(value, list) and all(isinstance(v, str) for v in value):
            chunks.append("\n".join(value))
    return "\n\n".join(chunks)


# --------------------------------------------------------------------------
# Metadata inference
# --------------------------------------------------------------------------


def _infer_title(text: str) -> str | None:
    match = _MD_H1.search(text)
    if match:
        return match.group("value").strip()
    for line in text.split("\n"):
        if line.strip():
            return line.strip()[:200]
    return None


def _infer_source(text: str) -> str | None:
    """First bolded standalone line, which is how our sources are formatted.

    A PDF loses the bold, so failing that: the short line just above the
    "Published:" line near the top (a title, then the issuer, then the date).
    """
    for match in _MD_BOLD_LINE.finditer(text):
        value = match.group("value").strip()
        if not re.match(r"(?i)published|date|as of", value):
            return _issuer(value)
    date = _DATE_LINE.search(text[:2000])
    if date:
        above = [line.strip() for line in text[: date.start()].splitlines() if line.strip()]
        if len(above) >= 2 and len(above[-1]) <= 80 and not above[-1].endswith((".", ":")):
            return _issuer(above[-1])
    return None


def _issuer(value: str) -> str | None:
    return value.split("—")[0].split(" - ")[0].strip() or None


def _infer_published(text: str) -> str | None:
    match = _DATE_LINE.search(text)
    if match:
        return match.group("value").strip().strip("*").strip()
    return None
