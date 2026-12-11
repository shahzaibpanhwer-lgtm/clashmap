"""Check quotes against source documents, strictly.

Used two ways: to score the single-prompt baseline in ``backend.eval``, and
behind "Check an AI answer" in the app, where someone pastes another tool's
answer and we report which of its quotes really are in the sources.

The extractor's own locator is deliberately forgiving: it grounds quotes the
pipeline itself produced. This module is the opposite. A quote passes only if
its words are in the source in that order, ignoring nothing but case,
whitespace and typographic look-alikes (curly quotes, dashes). An ellipsis
splits a quote into parts, and each part must appear, in order, in one
paragraph.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Literal

from backend.ingest.chunker import fold
from backend.models.schemas import IngestedDocument

Status = Literal["exact", "wrong_source", "close", "not_found"]

#: Shorter quotes say too little to check ("19 million" is in many documents).
MIN_QUOTE_CHARS = 12
#: A "close" quote shares at least this share of its words, in order, with
#: one sentence of the source.
CLOSE_RATIO = 0.7

_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|…|\[\s*\.\.\.\s*\])\s*")
_EDGE = " \t\n\"'“”‘’.,;:"


@dataclass
class QuoteCheck:
    quote: str
    status: Status
    claimed_doc: str | None = None
    found_doc: str | None = None
    paragraph_index: int | None = None
    source_text: str | None = None
    similarity: float = 0.0

    @property
    def verbatim(self) -> bool:
        return self.status in ("exact", "wrong_source")


@dataclass
class AuditSummary:
    checks: list[QuoteCheck] = field(default_factory=list)

    def count(self, status: Status) -> int:
        return sum(1 for c in self.checks if c.status == status)

    @property
    def total(self) -> int:
        return len(self.checks)

    @property
    def exact(self) -> int:
        return self.count("exact")

    @property
    def not_exact(self) -> int:
        return self.total - self.exact


def _parts(quote: str) -> list[str]:
    return [fold(p.strip(_EDGE)) for p in _ELLIPSIS.split(quote) if fold(p.strip(_EDGE))]


def _in_order(parts: list[str], text: str) -> bool:
    cursor = 0
    for part in parts:
        at = text.find(part, cursor)
        if at < 0:
            return False
        cursor = at + len(part)
    return True


def _locate(parts: list[str], document: IngestedDocument) -> int | None:
    """Index of the paragraph holding every part in order, else None."""
    for p in document.paragraphs:
        if _in_order(parts, fold(p.text)):
            return p.paragraph_index
    return None


def _closest(quote: str, documents: list[IngestedDocument]) -> tuple[float, str | None, int | None, str | None]:
    """Best sentence-level similarity, for quotes that are not verbatim."""
    target = fold(quote)
    best = (0.0, None, None, None)
    for d in documents:
        for p in d.paragraphs:
            for sentence in re.split(r"(?<=[.!?;])\s+", p.text):
                if not sentence.strip():
                    continue
                ratio = difflib.SequenceMatcher(None, target, fold(sentence)).ratio()
                if ratio > best[0]:
                    best = (ratio, d.meta.doc_id, p.paragraph_index, sentence.strip())
    return best


def check_quote(
    quote: str, documents: list[IngestedDocument], claimed_doc: str | None = None
) -> QuoteCheck:
    """Where, if anywhere, ``quote`` appears in ``documents``."""
    parts = _parts(quote)
    result = QuoteCheck(quote=quote.strip(), status="not_found", claimed_doc=claimed_doc)
    if not parts:
        return result

    order = sorted(documents, key=lambda d: d.meta.doc_id != claimed_doc)
    for d in order:
        index = _locate(parts, d)
        if index is not None:
            result.found_doc = d.meta.doc_id
            result.paragraph_index = index
            result.similarity = 1.0
            paragraph = d.paragraph(index)
            result.source_text = paragraph.text if paragraph else None
            wrong = claimed_doc is not None and d.meta.doc_id != claimed_doc
            result.status = "wrong_source" if wrong else "exact"
            return result

    ratio, doc_id, index, sentence = _closest(quote, documents)
    result.similarity = round(ratio, 3)
    if ratio >= CLOSE_RATIO:
        result.status = "close"
        result.found_doc, result.paragraph_index, result.source_text = doc_id, index, sentence
    return result


def audit(
    quotes: list[tuple[str, str | None]], documents: list[IngestedDocument]
) -> AuditSummary:
    """Check (quote, claimed doc id or None) pairs."""
    return AuditSummary([check_quote(q, documents, doc) for q, doc in quotes])


# --------------------------------------------------------------------------
# pulling quotes out of a pasted answer
# --------------------------------------------------------------------------

_QUOTED = re.compile(r"[\"“]([^\"“”\n]{%d,}?)[\"”]" % MIN_QUOTE_CHARS)


def _aliases(document: IngestedDocument) -> list[str]:
    """Names an answer might use for a source: its name, first word, file stem."""
    names = []
    for value in (document.meta.source_name, document.meta.title):
        if value:
            names.append(value)
            first = value.split()[0]
            if len(first) >= 4:
                names.append(first)
    if document.meta.filename:
        stem = document.meta.filename.rsplit(".", 1)[0]
        names.extend(p for p in re.split(r"[_\-\s]+", stem) if len(p) >= 4 and not p.isdigit())
    return list(dict.fromkeys(n for n in names if n))


def _claimed_source(line: str, documents: list[IngestedDocument]) -> str | None:
    """The one source a line of the answer names, if exactly one."""
    hits = {
        d.meta.doc_id
        for d in documents
        for name in _aliases(d)
        if re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", line, re.IGNORECASE)
    }
    return hits.pop() if len(hits) == 1 else None


def extract_quotes(answer: str, documents: list[IngestedDocument]) -> list[tuple[str, str | None]]:
    """Quoted passages in an answer, each with the source its line names.

    A quote is any text of at least ``MIN_QUOTE_CHARS`` characters between
    straight or curly double quotes. Its source is the single source named on
    the same line (a table row "| Halden | "..." |" names Halden); with no or
    several names on that line, the line above is tried, then none.
    """
    out: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    lines = answer.splitlines()
    for i, line in enumerate(lines):
        for match in _QUOTED.finditer(line):
            quote = match.group(1).strip()
            key = fold(quote)
            if key in seen or len(quote.split()) < 3:
                continue
            seen.add(key)
            context = line[: match.start()] + " " + line[match.end():]
            claimed = _claimed_source(context, documents)
            if claimed is None and i > 0:
                claimed = _claimed_source(lines[i - 1], documents)
            out.append((quote, claimed))
    return out
