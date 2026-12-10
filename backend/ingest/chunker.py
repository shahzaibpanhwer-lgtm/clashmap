"""Splitting documents into addressable paragraphs, and locating quotes.

Evidence-first is one of the three differentiators, so every claim has to point
back at an exact span of its source. That requires two things: paragraphs that
carry character offsets into the document text, and a way to re-locate a quote
the model gave us back in that text (models paraphrase whitespace and
punctuation even when told not to).
"""

from __future__ import annotations

import difflib
import re
import unicodedata

from backend.models.schemas import Paragraph

#: Two or more newlines, optionally with whitespace between: a paragraph break.
_PARA_SPLIT = re.compile(r"\n\s*\n")
_WS = re.compile(r"\s+")

#: Characters models habitually "improve" when echoing a quote.
_LOOKALIKES = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"',
    "–": "-", "—": "-", "−": "-",
    " ": " ", " ": " ", " ": " ",
    "…": "...",
}


def normalize_text(raw: str) -> str:
    """Canonicalize a document body without changing its length semantics.

    Line endings are unified and trailing spaces trimmed, so offsets computed
    here stay valid for everything downstream.
    """
    text = unicodedata.normalize("NFC", raw)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return text.strip("\n")


def fold(text: str) -> str:
    """Aggressively flatten text for matching only (never for offsets)."""
    for bad, good in _LOOKALIKES.items():
        text = text.replace(bad, good)
    return _WS.sub(" ", text).strip().lower()


def split_paragraphs(text: str) -> list[Paragraph]:
    """Split normalized text into paragraphs carrying char offsets.

    Markdown headings stay as their own paragraph, which means
    ``IngestedDocument.context_window`` naturally hands the verifier the
    section heading along with the body.
    """
    paragraphs: list[Paragraph] = []
    cursor = 0
    index = 0

    for piece in _PARA_SPLIT.split(text):
        stripped = piece.strip()
        if not stripped:
            cursor += len(piece)
            continue
        start = text.find(stripped, cursor)
        if start < 0:  # pragma: no cover - defensive
            start = cursor
        end = start + len(stripped)
        paragraphs.append(
            Paragraph(
                paragraph_index=index,
                text=stripped,
                char_start=start,
                char_end=end,
            )
        )
        cursor = end
        index += 1

    return paragraphs


def locate_quote(
    text: str, quote: str, paragraphs: list[Paragraph] | None = None
) -> tuple[int | None, int | None, int | None]:
    """Find ``quote`` in ``text``; return (paragraph_index, start, end).

    Three passes, cheapest first: exact, whitespace/punctuation-insensitive,
    then fuzzy. Returns ``(None, None, None)`` if the quote cannot be grounded
    at all -- which the extractor treats as a reason to drop the claim, because
    an ungrounded quote is a hallucinated one.
    """
    if not quote or not text:
        return (None, None, None)

    start = text.find(quote)
    if start >= 0:
        return _attach(start, start + len(quote), paragraphs)

    folded_text = fold(text)
    folded_quote = fold(quote)
    if not folded_quote:
        return (None, None, None)

    position = folded_text.find(folded_quote)
    if position >= 0:
        span = _project(text, folded_quote, position)
        if span:
            return _attach(span[0], span[1], paragraphs)

    # Fuzzy: salvage near-misses, but only confident ones.
    matcher = difflib.SequenceMatcher(None, folded_text, folded_quote)
    block = matcher.find_longest_match(0, len(folded_text), 0, len(folded_quote))
    if block.size >= max(20, int(len(folded_quote) * 0.6)):
        span = _project(text, folded_text[block.a : block.a + block.size], block.a)
        if span:
            return _attach(span[0], span[1], paragraphs)

    return (None, None, None)


def _project(text: str, folded_needle: str, folded_pos: int) -> tuple[int, int] | None:
    """Map a position in folded text back to offsets in the original text."""
    target_len = len(folded_needle)
    # Walk the original, folding incrementally, until we reach folded_pos.
    start = _unfold_index(text, folded_pos)
    if start is None:
        return None
    for end in range(start + target_len, min(len(text), start + target_len * 3) + 1):
        if fold(text[start:end]) == folded_needle:
            return (start, end)
    return None


def _unfold_index(text: str, folded_pos: int) -> int | None:
    """Original-text index corresponding to ``folded_pos`` in folded text."""
    count = 0
    previous_space = True
    for i, ch in enumerate(text):
        folded_ch = _LOOKALIKES.get(ch, ch)
        is_space = folded_ch.isspace()
        if is_space:
            if previous_space:
                continue
            previous_space = True
            count += 1
        else:
            previous_space = False
            count += len(folded_ch)
        if count > folded_pos:
            return i
    return None


def _attach(
    start: int, end: int, paragraphs: list[Paragraph] | None
) -> tuple[int | None, int, int]:
    """Attribute an offset span to the paragraph that contains it."""
    if not paragraphs:
        return (None, start, end)
    for p in paragraphs:
        if p.char_start <= start < p.char_end:
            return (p.paragraph_index, start, end)
    # Spans that straddle a break get the paragraph they start nearest.
    nearest = min(paragraphs, key=lambda p: abs(p.char_start - start))
    return (nearest.paragraph_index, start, end)
