"""Tests for document parsing across the four supported formats."""

import json

import pytest

from backend.ingest.parsers import (
    UnsupportedDocument,
    build_document,
    parse_bytes,
    parse_file,
)


def test_parse_markdown_fixture(fixtures_dir):
    doc = parse_file(fixtures_dir / "gold_2027_a.md")
    assert doc.meta.doc_id == "gold_2027_a"
    assert doc.meta.title == "Precious Metals Outlook 2027"
    assert doc.meta.source_name == "Aurum Capital Research"
    assert doc.meta.published == "14 January 2026"
    assert doc.meta.paragraph_count == len(doc.paragraphs)
    assert doc.meta.char_count == len(doc.text)


def test_parse_plain_text():
    doc = parse_bytes(b"One claim here.\n\nAnother claim.", filename="note.txt")
    assert len(doc.paragraphs) == 2
    assert doc.meta.media_type == "text/plain"


def test_parse_pdf(sample_pdf):
    doc = parse_bytes(sample_pdf, filename="report.pdf", doc_id="pdf_doc")
    assert "3,450/oz" in doc.text
    assert "1,180 tonnes" in doc.text
    assert doc.meta.media_type == "application/pdf"
    assert doc.paragraphs


def test_parse_pdf_without_text_is_rejected():
    from backend.tests.conftest import build_pdf

    # A PDF with no text content: the scanned-document case, out of scope.
    empty = build_pdf([])
    with pytest.raises(UnsupportedDocument, match="No extractable text"):
        parse_bytes(empty, filename="scan.pdf")


def test_parse_json_object_with_metadata():
    payload = {
        "title": "Advisor call",
        "source": "Acme Research",
        "date": "2026-02-01",
        "transcript": "Gold goes up.\n\nRates come down.",
    }
    doc = parse_bytes(json.dumps(payload).encode(), filename="t.json")
    assert doc.meta.title == "Advisor call"
    assert doc.meta.source_name == "Acme Research"
    assert doc.meta.published == "2026-02-01"
    assert "Gold goes up." in doc.text


def test_parse_json_list_of_records():
    payload = [{"text": "First record."}, {"content": "Second record."}]
    doc = parse_bytes(json.dumps(payload).encode(), filename="t.json")
    assert "First record." in doc.text
    assert "Second record." in doc.text


def test_parse_json_without_obvious_text_key_degrades_gracefully():
    payload = {"observation": "The committee held rates steady this quarter."}
    doc = parse_bytes(json.dumps(payload).encode(), filename="t.json")
    assert "committee held rates steady" in doc.text


def test_invalid_json_is_rejected():
    with pytest.raises(UnsupportedDocument, match="Invalid JSON"):
        parse_bytes(b"{not json", filename="t.json")


def test_unsupported_extension_is_rejected():
    with pytest.raises(UnsupportedDocument, match="unsupported type"):
        parse_bytes(b"x", filename="sheet.xlsx")


def test_build_document_infers_nothing_when_given_metadata():
    doc = build_document(
        "# Inferred\n\nBody.",
        doc_id="d1",
        title="Explicit",
        source_name="Explicit Source",
        published="2026-01-01",
    )
    assert doc.meta.title == "Explicit"
    assert doc.meta.source_name == "Explicit Source"
    assert doc.meta.published == "2026-01-01"


def test_context_window_includes_neighbours(fixtures_dir):
    doc = parse_file(fixtures_dir / "gold_2027_c.md")
    target = next(
        p for p in doc.paragraphs if "no rate cuts in 2027" in p.text
    )
    window = doc.context_window(target.paragraph_index)
    assert "## Monetary policy" in window
    assert "no rate cuts in 2027" in window
    assert len(window) > len(target.text)
