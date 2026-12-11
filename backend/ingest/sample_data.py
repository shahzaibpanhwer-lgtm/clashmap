"""Bundled sample corpora, and the adapter for the official PS-04 dataset.

Two sources of documents:

* ``gold_2027`` -- our own labelled corpus, written before any agent existed
  and paired with ``answer_key.json``. This is what ``eval`` scores against.
* ``ps04_advisor_transcripts.json`` -- the official sample. We have not seen
  the file, so ``load_ps04`` sniffs for its shape and is deliberately the only
  place that needs changing once it lands.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.ingest.parsers import build_document
from backend.models.schemas import IngestedDocument

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
ANSWER_KEY = FIXTURES_DIR / "answer_key.json"
PS04_FILENAME = "ps04_advisor_transcripts.json"


class SampleNotFound(FileNotFoundError):
    """Raised when a requested sample topic is not bundled."""


# --------------------------------------------------------------------------
# Our labelled corpus
# --------------------------------------------------------------------------


def load_answer_key() -> dict[str, Any]:
    return json.loads(ANSWER_KEY.read_text(encoding="utf-8"))


def load_gold_corpus() -> list[IngestedDocument]:
    """The three synthetic gold-outlook documents, in publication order."""
    key = load_answer_key()
    documents: list[IngestedDocument] = []
    for entry in key["documents"]:
        path = FIXTURES_DIR / entry["filename"]
        documents.append(
            build_document(
                path.read_text(encoding="utf-8"),
                doc_id=entry["doc_id"],
                source_name=entry.get("source_name"),
                published=entry.get("published"),
                filename=entry["filename"],
                media_type="text/markdown",
            )
        )
    return documents


# --------------------------------------------------------------------------
# Labelled suites: documents plus an answer key, for eval and as samples
# --------------------------------------------------------------------------

REPO_DIR = FIXTURES_DIR.parent.parent.parent
#: suite name -> folder holding answer_key.json and the documents it names
SUITES: dict[str, Path] = {
    "gold_2027": FIXTURES_DIR,
    "copper_2027": FIXTURES_DIR / "copper_2027",
    "ev_2027": REPO_DIR / "samples" / "ev_2027",
    "semis_2027": REPO_DIR / "samples" / "semis_2027",
}


def load_suite(name: str) -> tuple[list[IngestedDocument], dict[str, Any]]:
    """Documents and answer key of one labelled suite, in publication order."""
    from backend.ingest.parsers import parse_file

    folder = SUITES.get(_slug(name))
    if folder is None:
        raise SampleNotFound(f"no labelled suite '{name}'. Available: {', '.join(SUITES)}")
    key = json.loads((folder / "answer_key.json").read_text(encoding="utf-8"))
    documents: list[IngestedDocument] = []
    for entry in key["documents"]:
        path = folder / entry["filename"]
        if path.suffix.lower() in (".md", ".txt"):
            doc = build_document(
                path.read_text(encoding="utf-8"),
                doc_id=entry["doc_id"],
                source_name=entry.get("source_name"),
                published=entry.get("published"),
                filename=entry["filename"],
                media_type="text/markdown",
            )
        else:
            doc = parse_file(path, doc_id=entry["doc_id"])
            doc.meta.source_name = entry.get("source_name") or doc.meta.source_name
            doc.meta.published = entry.get("published") or doc.meta.published
        documents.append(doc)
    return documents, key


# --------------------------------------------------------------------------
# Official PS-04 dataset adapter
# --------------------------------------------------------------------------


def ps04_path() -> Path:
    return FIXTURES_DIR / PS04_FILENAME


def load_ps04(topic: str | None = None) -> dict[str, list[IngestedDocument]]:
    """Load the official advisor-transcript dataset, grouped by topic.

    The file ships as "5 topic groups of 2-4 advisor transcripts each, with key
    points and sentiment". We do not yet know the exact field names, so this
    accepts the handful of plausible shapes:

    * ``{"topics": [{"topic": ..., "transcripts": [...]}, ...]}``
    * ``{"<topic name>": [ {...}, ... ], ...}``
    * ``[ {"topic": ..., "transcript": ...}, ... ]``

    When the real file arrives, only this function should need editing.
    """
    path = ps04_path()
    if not path.exists():
        raise SampleNotFound(
            f"{PS04_FILENAME} is not bundled yet. Drop it in {FIXTURES_DIR} "
            "and re-run; load_ps04() is the only adapter that should need "
            "changing."
        )

    payload = json.loads(path.read_text(encoding="utf-8"))
    groups = _group_ps04(payload)

    out: dict[str, list[IngestedDocument]] = {}
    for topic_name, records in groups.items():
        documents = []
        for i, record in enumerate(records):
            documents.append(_ps04_document(record, topic_name, i))
        if documents:
            out[_slug(topic_name)] = documents

    if topic is not None:
        slug = _slug(topic)
        if slug not in out:
            raise SampleNotFound(
                f"topic '{topic}' not in {PS04_FILENAME}. "
                f"Available: {', '.join(sorted(out))}"
            )
        return {slug: out[slug]}
    return out


def _group_ps04(payload: Any) -> dict[str, list[dict[str, Any]]]:
    """Coerce whatever shape the file has into {topic: [records]}."""
    groups: dict[str, list[dict[str, Any]]] = {}

    if isinstance(payload, dict):
        for container_key in ("topics", "groups", "data", "items", "records"):
            value = payload.get(container_key)
            if isinstance(value, list):
                for entry in value:
                    if not isinstance(entry, dict):
                        continue
                    name = str(
                        entry.get("topic")
                        or entry.get("name")
                        or entry.get("title")
                        or f"group_{len(groups)}"
                    )
                    inner = _first_list(entry)
                    groups.setdefault(name, []).extend(inner or [entry])
                return groups
        # Plain mapping of topic -> list of transcripts.
        for name, value in payload.items():
            if isinstance(value, list):
                groups.setdefault(str(name), []).extend(
                    v for v in value if isinstance(v, dict)
                )
        if groups:
            return groups

    if isinstance(payload, list):
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("topic") or entry.get("group") or "sample")
            inner = _first_list(entry)
            groups.setdefault(name, []).extend(inner or [entry])

    return groups


def _first_list(entry: dict[str, Any]) -> list[dict[str, Any]] | None:
    for key in ("transcripts", "documents", "sources", "advisors", "reports", "items"):
        value = entry.get(key)
        if isinstance(value, list) and all(isinstance(v, dict) for v in value):
            return value
    return None


def _ps04_document(
    record: dict[str, Any], topic_name: str, index: int
) -> IngestedDocument:
    from backend.ingest.parsers import _record_text  # local: shared sniffing

    body = _record_text(record)

    # "key points" are often a list alongside the transcript; fold them in so
    # the extractor sees them, since they are claims too.
    extras: list[str] = []
    for key in ("key_points", "keyPoints", "highlights", "takeaways"):
        value = record.get(key)
        if isinstance(value, list):
            points = "\n".join(f"- {v}" for v in value if isinstance(v, str))
            if points:
                extras.append(f"## Key points\n\n{points}")
    sentiment = record.get("sentiment")
    if isinstance(sentiment, str) and sentiment.strip():
        extras.append(f"## Stated sentiment\n\n{sentiment}")

    full = "\n\n".join([body, *extras]).strip()

    source = next(
        (
            str(record[k])
            for k in ("advisor", "source", "firm", "author", "name")
            if isinstance(record.get(k), str)
        ),
        f"Advisor {index + 1}",
    )
    published = next(
        (
            str(record[k])
            for k in ("date", "published", "published_at", "as_of")
            if record.get(k)
        ),
        None,
    )

    return build_document(
        full,
        doc_id=f"{_slug(topic_name)}_{index + 1}",
        title=str(record.get("title") or f"{topic_name} - {source}"),
        source_name=source,
        published=published,
        filename=PS04_FILENAME,
        media_type="application/json",
    )


def _slug(value: str) -> str:
    out = "".join(c.lower() if c.isalnum() else "_" for c in value)
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_") or "topic"


# --------------------------------------------------------------------------
# Unified entry point used by the API
# --------------------------------------------------------------------------


def available_topics() -> list[str]:
    topics = list(SUITES)
    if ps04_path().exists():
        try:
            topics.extend(sorted(load_ps04()))
        except Exception:  # noqa: BLE001 - a malformed sample must not 500
            pass
    return topics


def load_sample(topic: str = "gold_2027") -> list[IngestedDocument]:
    """Load one bundled sample topic by name."""
    if _slug(topic) == "gold_2027":
        return load_gold_corpus()
    if _slug(topic) in SUITES:
        return load_suite(topic)[0]
    groups = load_ps04(topic)
    return next(iter(groups.values()))
