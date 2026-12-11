"""The exported report, built from the recorded gold run."""

import json

from backend.app.replay import RECORDINGS_DIR
from backend.models.schemas import AnalysisResult
from backend.report.export import build_outline, clean, to_html, to_markdown


def gold() -> AnalysisResult:
    data = json.loads((RECORDINGS_DIR / "gold_2027.json").read_text(encoding="utf-8"))
    return AnalysisResult.model_validate(data["result"])


def test_sections_follow_the_verifier():
    result = gold()
    outline = build_outline(result)
    sections = {s.heading: s for s in outline.sections}
    assert len(sections["Contradictions"].items) == 4
    assert len(sections["Explained differences"].items) == 2
    assert len(sections["Where the sources agree"].items) == 4
    assert outline.title == "ClashMap report: gold 2027"
    assert len(outline.stats) == len(result.trace)


def test_markdown_cites_sources_by_name_with_paragraphs():
    md = to_markdown(gold())
    assert "> — Aurum Capital Research, 2026-01-14, paragraph" in md
    assert "gold_2027_a" not in md.split("## Summary")[1]  # ids only in the file column
    assert "## How this was produced" in md and "Total:" in md


def test_the_verifier_trail_appears_in_both_formats():
    result = gold()
    first = next(f for f in result.findings if f.verifier_status == "CONFIRMED")
    first.verifier_trail = ["First look: unsure.", "Second look: confirmed."]
    assert "**How the verifier decided:**\n\n1. First look: unsure." in to_markdown(result)
    assert "<b>How the verifier decided</b><li>First look: unsure.</li>" in to_html(result)


def test_html_escapes_model_text():
    result = gold()
    result.executive_summary = "<script>alert(1)</script>"
    page = to_html(result)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_clean_drops_claim_ids_and_names_sources():
    metas = gold().documents
    text = "Aurum (gold_2027_a_c06) disagrees with gold_2027_b."
    assert clean(text, metas) == "Aurum disagrees with Northbridge Research."


def test_display_subject_restores_acronyms_and_names():
    from backend.report.export import display_subject

    texts = [
        "LFP chemistry continues to win share.",
        "European EV sales growth will slow down in 2027.",
        "Vehicle prices outside China are still too high.",
    ]
    assert display_subject("lfp battery market share", texts) == "LFP battery market share"
    assert display_subject("ev charging", texts) == "EV charging"
    assert display_subject("vehicle prices outside china", texts) == "Vehicle prices outside China"
