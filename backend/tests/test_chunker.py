"""Tests for paragraph splitting and quote grounding."""

import pytest

from backend.ingest.chunker import (
    fold,
    locate_quote,
    normalize_text,
    split_paragraphs,
)

TEXT = normalize_text(
    """# Title

**Source Name**
Published: 1 March 2026

## Section one

First body paragraph with a figure of 3,650 tonnes in it.

Second body paragraph says something else entirely.
"""
)


def test_normalize_unifies_line_endings_and_trims():
    assert normalize_text("a\r\nb   \r\n") == "a\nb"


def test_split_paragraphs_offsets_round_trip():
    paragraphs = split_paragraphs(TEXT)
    assert len(paragraphs) >= 4
    for p in paragraphs:
        assert TEXT[p.char_start : p.char_end] == p.text


def test_split_paragraphs_indices_are_sequential():
    paragraphs = split_paragraphs(TEXT)
    assert [p.paragraph_index for p in paragraphs] == list(range(len(paragraphs)))


def test_headings_are_their_own_paragraph():
    paragraphs = split_paragraphs(TEXT)
    assert any(p.text == "## Section one" for p in paragraphs)


def test_locate_quote_exact():
    paragraphs = split_paragraphs(TEXT)
    index, start, end = locate_quote(TEXT, "3,650 tonnes", paragraphs)
    assert TEXT[start:end] == "3,650 tonnes"
    assert paragraphs[index].text.startswith("First body paragraph")


def test_locate_quote_tolerates_reflowed_whitespace():
    """Models re-emit quotes with whitespace changed; we must still ground them."""
    paragraphs = split_paragraphs(TEXT)
    index, start, end = locate_quote(
        TEXT, "First   body\nparagraph with a figure", paragraphs
    )
    assert index is not None
    assert TEXT[start:end].startswith("First body paragraph")


def test_locate_quote_tolerates_smart_quotes_and_dashes():
    text = normalize_text('He said "gold rises" - clearly.')
    paragraphs = split_paragraphs(text)
    index, start, end = locate_quote(text, '“gold rises”', paragraphs)
    assert index is not None
    assert text[start:end] == '"gold rises"'


def test_locate_quote_rejects_absent_text():
    """An ungrounded quote is a hallucinated one, and must not be salvaged."""
    paragraphs = split_paragraphs(TEXT)
    assert locate_quote(TEXT, "silver will collapse entirely", paragraphs) == (
        None,
        None,
        None,
    )


def test_locate_quote_handles_empty_inputs():
    assert locate_quote("", "x") == (None, None, None)
    assert locate_quote("x", "") == (None, None, None)


def test_fold_is_case_and_space_insensitive():
    assert fold("  Hello   World ") == fold("hello world")
