"""Render a sample set's Markdown reports to PDF.

    python3 scripts/make_sample_pdfs.py samples/semis_2027

Reads ``<dir>/src/<name>.md`` for every document in ``<dir>/answer_key.json``
and writes the PDF named in the key next to it. Supports the small subset of
Markdown the samples use: ``#`` title, ``##`` headings, a ``**bold**`` byline,
a ``Published:`` line and plain paragraphs. No running footers: page furniture
would split sentences across page breaks and make the test about PDF parsing
rather than reasoning. Needs reportlab.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

ACCENTS = ["#1f4e79", "#7a2e2e", "#2e6b4f", "#5b3f7a"]


def styles(accent: str) -> dict[str, ParagraphStyle]:
    return {
        "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=20, leading=24,
                                textColor=colors.HexColor(accent), spaceAfter=6),
        "byline": ParagraphStyle("byline", fontName="Helvetica-Bold", fontSize=10.5, leading=14,
                                 textColor=colors.HexColor("#333333")),
        "date": ParagraphStyle("date", fontName="Helvetica", fontSize=9.5, leading=13,
                               textColor=colors.HexColor("#666666"), spaceAfter=4),
        "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=12.5, leading=16,
                             textColor=colors.HexColor(accent), spaceBefore=12, spaceAfter=4),
        "body": ParagraphStyle("body", fontName="Times-Roman", fontSize=11, leading=15,
                               alignment=TA_JUSTIFY, spaceAfter=7),
    }


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render(md: str, out: Path, accent: str, notice: str) -> None:
    st = styles(accent)
    story = []
    for block in re.split(r"\n\s*\n", md.strip()):
        block = " ".join(line.strip() for line in block.splitlines())
        if block.startswith("# "):
            story.append(Paragraph(escape(block[2:]), st["title"]))
        elif block.startswith("## "):
            story.append(Paragraph(escape(block[3:]), st["h2"]))
        elif block.startswith("**") and block.endswith("**"):
            story.append(Paragraph(escape(block.strip("*")), st["byline"]))
        elif block.startswith("Published:"):
            story.append(Paragraph(escape(block), st["date"]))
            story.append(Paragraph(escape(notice), st["date"]))
            story.append(HRFlowable(width="100%", thickness=1.2, color=colors.HexColor(accent),
                                    spaceBefore=4, spaceAfter=10))
        else:
            story.append(Paragraph(escape(block), st["body"]))
    story.append(Spacer(1, 6))

    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm,
                      topMargin=20 * mm, bottomMargin=22 * mm, title=md.splitlines()[0][2:],
                      author="ClashMap sample").build(story)


def main(folder: str) -> None:
    root = Path(folder)
    key = json.loads((root / "answer_key.json").read_text(encoding="utf-8"))
    for i, entry in enumerate(key["documents"]):
        stem = entry["doc_id"].rsplit("_", 1)[-1]
        md = (root / "src" / f"{stem}.md").read_text(encoding="utf-8")
        notice = "Fictional sample report for testing ClashMap: the organisation and all figures are invented."
        render(md, root / entry["filename"], ACCENTS[i % len(ACCENTS)], notice)
        print("wrote", root / entry["filename"])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "samples/semis_2027")
