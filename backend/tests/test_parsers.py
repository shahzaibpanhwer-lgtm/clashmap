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


def test_pdf_paragraph_gaps_become_paragraphs():
    from backend.tests.conftest import build_pdf

    pdf = build_pdf([
        "Gold will average $3,450/oz in 2027, driven by",
        "central bank demand.",
        "",
        "Mine supply will reach 3,650 tonnes in 2027.",
    ])
    doc = parse_bytes(pdf, filename="report.pdf")
    assert [p.text for p in doc.paragraphs] == [
        "Gold will average $3,450/oz in 2027, driven by\ncentral bank demand.",
        "Mine supply will reach 3,650 tonnes in 2027.",
    ]
    for p in doc.paragraphs:
        assert doc.text[p.char_start:p.char_end] == p.text


def test_two_column_pdf_keeps_reading_order():
    from backend.tests.conftest import build_pdf

    # Left column then right column, side by side on the page. Layout mode
    # would put "Left one" and "Right one" on the same line.
    content = (
        "BT /F1 12 Tf 72 720 Td 16 TL (Left one.) Tj T* (Left two.) Tj T* (Left three.) Tj ET\n"
        "BT /F1 12 Tf 330 720 Td 16 TL (Right one.) Tj T* (Right two.) Tj T* (Right three.) Tj ET"
    )
    doc = parse_bytes(build_pdf([], content=content), filename="cols.pdf")
    assert doc.text.index("Left three.") < doc.text.index("Right one.")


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


def test_source_is_the_line_above_the_date_when_bold_is_lost():
    from backend.ingest.parsers import _infer_source

    pdf_text = "Chips After the Boom\n\nBrightwater Technology Equity — Semiconductor Desk\nPublished: 12 May 2026\n\nSummary"
    assert _infer_source(pdf_text) == "Brightwater Technology Equity"
    # a lone line above the date is a title, not an issuer
    assert _infer_source("Chips After the Boom\nPublished: 12 May 2026") is None
    # a sentence above the date is not an issuer either
    assert _infer_source("Title\nWe wrote this note.\nPublished: 12 May 2026") is None
