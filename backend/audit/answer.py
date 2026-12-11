"""Check an AI answer: are its quotes and figures really in the sources?

Someone pastes what another assistant said about the same documents. Every
quoted passage and every figure in it is checked, without a model call,
against the documents of this analysis:

* **verbatim** -- in a source the answer names for it (or, when the answer
  names none, in some source);
* **wrong_source** -- in the sources, but only in one the answer did not name;
* **reworded** -- a quote whose words are close to, but not, a real sentence
  (the real sentence is returned);
* **not_found** -- in none of the sources.

Which source a passage is "named for" is read from the answer's layout: the
column header of a Markdown table, else the source names earlier on the same
line, else every name on the line, else the single name on the line above.
When a line names two sources, a passage found in either counts as verbatim:
the check only flags what it can stand behind.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from backend.audit.quotes import _QUOTED, MIN_QUOTE_CHARS, _aliases, check_quote
from backend.ingest.chunker import fold
from backend.models.schemas import IngestedDocument

Status = Literal["verbatim", "wrong_source", "reworded", "not_found"]

MAX_ANSWER_CHARS = 60_000

_FIGURE = re.compile(
    r"(?<![\w.,/])(?P<cur>[$€£])?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?P<unit>\s?(?:%|percent\b|per cent\b|million\b|billion\b|trillion\b|bn\b|mn\b|"
    r"m\b|k\b|kt\b|Mt\b|tonnes\b|tons\b|t\b|TWh\b|GWh\b|MWh\b|kWh\b|/kWh\b|/oz\b|/t\b|"
    r"bp\b|bps\b|basis points\b|x\b))?",
    re.IGNORECASE,
)


class CheckedItem(BaseModel):
    kind: Literal["quote", "figure"]
    text: str
    status: Status
    line: str = Field(description="The line of the answer it came from, trimmed.")
    named_docs: list[str] = Field(default_factory=list)
    found_doc: str | None = None
    paragraph_index: int | None = None
    source_text: str | None = None
    similarity: float = 0.0


Verdict = Literal["confirmed", "explained", "rejected"]


class CoverageItem(BaseModel):
    """Does the answer mention one contradiction ClashMap judged? (coverage.py)"""

    finding_id: str
    subject: str
    verdict: Verdict
    mentioned: bool
    line: str | None = Field(default=None, description="The answer line that mentions it.")


class AnswerCheck(BaseModel):
    items: list[CheckedItem]
    counts: dict[str, int]
    sources: dict[str, str] = Field(description="doc_id -> source name, for display.")
    coverage: list[CoverageItem] = Field(
        default_factory=list,
        description="ClashMap's contradictions, and whether the answer mentions each.",
    )

    @property
    def flagged(self) -> list[CheckedItem]:
        return [i for i in self.items if i.status != "verbatim"]


# --------------------------------------------------------------------------
# who does a passage belong to
# --------------------------------------------------------------------------


def _alias_table(documents: list[IngestedDocument]) -> list[tuple[str, str]]:
    """(alias, doc_id) pairs, leaving out any alias two documents share
    ("gold" from gold_2027_a.md and gold_2027_b.md names neither)."""
    owners: dict[str, set[str]] = {}
    for d in documents:
        for name in _aliases(d):
            owners.setdefault(name.lower(), set()).add(d.meta.doc_id)
    return [(name, ids.pop()) for name, ids in owners.items() if len(ids) == 1]


def _blank_quotes(text: str) -> str:
    """The line with quoted passages blanked out, keeping positions."""
    return _QUOTED.sub(lambda m: " " * len(m.group(0)), text)


def _mentions(text: str, documents: list[IngestedDocument]) -> list[tuple[int, str]]:
    """(position, doc_id) for every source name outside quotes in ``text``."""
    text = _blank_quotes(text)
    found: list[tuple[int, str]] = []
    for name, doc_id in _alias_table(documents):
        for m in re.finditer(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", text, re.IGNORECASE):
            found.append((m.start(), doc_id))
    return sorted(found)


def _cells(line: str) -> list[tuple[int, int]]:
    """Spans of the cells of a Markdown table row."""
    bars = [m.start() for m in re.finditer(r"\|", line)]
    return [(a + 1, b) for a, b in zip(bars, bars[1:])]


def _is_table_row(line: str) -> bool:
    return line.strip().startswith("|") and line.count("|") >= 3


def _is_separator(line: str) -> bool:
    return bool(re.fullmatch(r"\s*\|?[\s:\-|]+\|?\s*", line)) and "-" in line


class _Attributor:
    def __init__(self, lines: list[str], documents: list[IngestedDocument]) -> None:
        self.lines = lines
        self.documents = documents
        self.header: dict[int, str] = {}  # column -> doc_id, for the current table
        self.header_line = -1

    def at(self, i: int, pos: int) -> list[str]:
        line = self.lines[i]
        if _is_table_row(line) and self.header and i > self.header_line:
            for col, (a, b) in enumerate(_cells(line)):
                if a <= pos < b and col in self.header:
                    return [self.header[col]]
        mentions = _mentions(line, self.documents)
        before = [doc for at, doc in mentions if at < pos]
        if before:
            # The nearest name before the passage, plus any other name on the
            # line, so "A and B disagree: x" accepts x from A or B.
            ordered = [before[-1]] + [d for _, d in mentions if d != before[-1]]
            return list(dict.fromkeys(ordered))
        if mentions:
            return list(dict.fromkeys(d for _, d in mentions))
        for j in range(i - 1, -1, -1):
            if self.lines[j].strip():
                above = {d for _, d in _mentions(self.lines[j], self.documents)}
                return [above.pop()] if len(above) == 1 else []
        return []

    def see(self, i: int) -> None:
        """Track the header row of the table line ``i`` belongs to."""
        line = self.lines[i]
        if not _is_table_row(line):
            self.header, self.header_line = {}, -1
            return
        nxt = self.lines[i + 1] if i + 1 < len(self.lines) else ""
        if _is_separator(nxt):
            header: dict[int, str] = {}
            for col, (a, b) in enumerate(_cells(line)):
                names = {d for _, d in _mentions(line[a:b], self.documents)}
                if len(names) == 1:
                    header[col] = names.pop()
            self.header, self.header_line = header, i


# --------------------------------------------------------------------------
# figures
# --------------------------------------------------------------------------


def _value(num: str) -> float:
    return float(num.replace(",", ""))


_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_DAY_BEFORE = re.compile(rf"^\s*(?:st|nd|rd|th)?\s+{_MONTH}\b", re.IGNORECASE)
_DAY_AFTER = re.compile(rf"\b{_MONTH}\s*$", re.IGNORECASE)


def _figures_in(text: str) -> list[re.Match[str]]:
    out = []
    for m in _FIGURE.finditer(text):
        num, cur, unit = m.group("num"), m.group("cur"), (m.group("unit") or "").strip()
        value = _value(num)
        bare = not cur and not unit and "." not in num and "," not in num
        if bare and (value < 10 or 1900 <= value <= 2100):
            continue  # list markers, counts of things, years
        if bare and value <= 31 and (
            _DAY_BEFORE.match(text[m.end():]) or _DAY_AFTER.search(text[: m.start()])
        ):
            continue  # the day of a date: "10 February", "May 20"
        out.append(m)
    return out


def _sentence_with(document: IngestedDocument, value: float) -> tuple[int | None, str | None]:
    for p in document.paragraphs:
        for sentence in re.split(r"(?<=[.!?;])\s+", p.text):
            if any(_value(m.group("num")) == value for m in _FIGURE.finditer(sentence)):
                return p.paragraph_index, sentence.strip()
    return None, None


def _check_figure(value: float, named: list[str], numbers: dict[str, set[float]]) -> tuple[Status, str | None]:
    holders = [doc for doc, values in numbers.items() if value in values]
    if not holders:
        return "not_found", None
    in_named = [d for d in holders if d in named]
    if in_named:
        return "verbatim", in_named[0]
    if not named:
        return "verbatim", holders[0]
    return "wrong_source", holders[0]


# --------------------------------------------------------------------------
# the check
# --------------------------------------------------------------------------


def check_answer(answer: str, documents: list[IngestedDocument]) -> AnswerCheck:
    lines = answer[:MAX_ANSWER_CHARS].splitlines()
    by_id = {d.meta.doc_id: d for d in documents}
    numbers = {
        d.meta.doc_id: {_value(m.group("num")) for m in _FIGURE.finditer(d.text)} for d in documents
    }
    who = _Attributor(lines, documents)
    items: list[CheckedItem] = []
    seen: set[tuple[str, str]] = set()

    for i, line in enumerate(lines):
        who.see(i)
        if _is_separator(line) or (_is_table_row(line) and i == who.header_line):
            continue
        shown = line.strip()[:240]
        quoted: list[tuple[int, int]] = []

        for m in _QUOTED.finditer(line):
            quote = m.group(1).strip()
            if len(quote) < MIN_QUOTE_CHARS or len(quote.split()) < 3:
                continue
            quoted.append(m.span())
            named = who.at(i, m.start())
            key = ("quote", fold(quote))
            if key in seen:
                continue
            seen.add(key)
            check = check_quote(quote, documents, named[0] if named else None)
            status: Status
            if check.status in ("exact", "wrong_source"):
                status = "verbatim" if not named or check.found_doc in named else "wrong_source"
            elif check.status == "close":
                status = "reworded"
            else:
                status = "not_found"
            items.append(CheckedItem(
                kind="quote", text=quote, status=status, line=shown, named_docs=named,
                found_doc=check.found_doc, paragraph_index=check.paragraph_index,
                source_text=check.source_text, similarity=check.similarity,
            ))

        for m in _figures_in(line):
            if any(a <= m.start() < b for a, b in quoted):
                continue  # already checked as part of its quote
            named = who.at(i, m.start())
            value = _value(m.group("num"))
            text = m.group(0).strip()
            key = ("figure", f"{value}|{','.join(sorted(named))}")
            if key in seen:
                continue
            seen.add(key)
            status, found = _check_figure(value, named, numbers)
            index, sentence = _sentence_with(by_id[found], value) if found else (None, None)
            items.append(CheckedItem(
                kind="figure", text=text, status=status, line=shown, named_docs=named,
                found_doc=found, paragraph_index=index, source_text=sentence,
                similarity=1.0 if found else 0.0,
            ))

    counts = {s: sum(1 for it in items if it.status == s) for s in ("verbatim", "wrong_source", "reworded", "not_found")}
    sources = {d.meta.doc_id: d.meta.source_name or d.meta.title for d in documents}
    return AnswerCheck(items=items, counts=counts, sources=sources)
