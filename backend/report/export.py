"""The analysis as a document an analyst can keep: Markdown or printable HTML.

Both formats are rendered from one outline (``build_outline``), so they never
disagree. Only verified content goes in the main sections; the false alarms the
verifier threw out get their own section, because what was rejected, and why,
is part of the answer.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from dataclasses import dataclass, field

from backend.models.schemas import AnalysisResult, Claim, DocumentMeta, Finding

ID = r"[a-z0-9-]+(?:_[a-z0-9-]+){2,}"
CLAIM_ID_REF = re.compile(rf"\s*\({ID}(?:\s*(?:,|and)\s*{ID})*\)", re.IGNORECASE)

STATUS_WORD = {
    "CONFIRMED": "Confirmed by the verifier",
    "DOWNGRADED": "Explained by the verifier",
    "REJECTED": "Rejected by the verifier",
    "NOT_CHECKED": "Not verified",
}
TYPE_HELP = {
    "DIRECT": "opposite claims about the same thing",
    "NUMERIC": "different figures for the same quantity",
    "TEMPORAL": "a newer source updates an older view, or different periods",
    "CONDITIONAL": "each claim rests on a different condition",
}


@dataclass
class Quote:
    source: str
    published: str | None
    text: str
    paragraph: int


@dataclass
class Item:
    title: str
    meta: str = ""
    body: str = ""
    steps: list[str] = field(default_factory=list)
    quotes: list[Quote] = field(default_factory=list)


@dataclass
class Section:
    heading: str
    intro: str = ""
    items: list[Item] = field(default_factory=list)
    numbered: bool = False


@dataclass
class Outline:
    title: str
    subtitle: str
    sources: list[DocumentMeta]
    summary: str
    sections: list[Section]
    stats: list[tuple[str, str, str, str, str]]
    totals: str
    warnings: list[str]


def source_name(meta: DocumentMeta | None, fallback: str) -> str:
    return (meta.source_name or meta.title) if meta else fallback


def clean(text: str | None, metas: list[DocumentMeta]) -> str:
    """Drop internal claim ids and name sources instead of document ids."""
    out = CLAIM_ID_REF.sub("", text or "")
    for meta in metas:
        if "_" in meta.doc_id:
            out = re.sub(
                rf"(?<![\w-]){re.escape(meta.doc_id)}(?![\w-])",
                source_name(meta, meta.doc_id), out, flags=re.IGNORECASE,
            )
    return re.sub(r"\s{2,}", " ", out).strip()


def _quotes(finding: Finding, claims: dict[str, Claim], metas: dict[str, DocumentMeta]) -> list[Quote]:
    refs = finding.evidence or [
        claims[c] for c in finding.claim_ids if c in claims
    ]
    out = []
    for ref in refs:
        meta = metas.get(ref.doc_id)
        out.append(Quote(source_name(meta, ref.doc_id), meta.published if meta else None,
                         ref.quote, ref.paragraph_index))
    return out


def _item(finding: Finding, result: AnalysisResult, claims, metas, *, with_type: bool) -> Item:
    docs = result.documents
    case_texts = [c.quote for c in result.claims]
    bits = []
    if with_type and finding.contradiction_type:
        kind = finding.contradiction_type
        bits.append(f"{kind.title()}: {TYPE_HELP.get(kind, '')}".rstrip(": "))
    if finding.kind == "CONTRADICTION":
        bits.append(STATUS_WORD[finding.verifier_status])
        if finding.original_contradiction_type and finding.original_contradiction_type != finding.contradiction_type:
            bits.append(f"the judge had called it {finding.original_contradiction_type.lower()}")
    bits.append(f"confidence {round(finding.confidence * 100)}%")
    body = finding.verifier_reason or finding.rationale
    return Item(
        title=display_subject(finding.subject, case_texts),
        meta=" · ".join(bits),
        body=clean(body, docs),
        steps=[clean(s, docs) for s in finding.verifier_trail],
        quotes=_quotes(finding, claims, metas),
    )


def build_outline(result: AnalysisResult) -> Outline:
    metas = {m.doc_id: m for m in result.documents}
    claims = {c.claim_id: c for c in result.claims}
    contradictions = [f for f in result.findings if f.kind == "CONTRADICTION"]
    genuine = [f for f in contradictions if f.verifier_status in ("CONFIRMED", "NOT_CHECKED")]
    explained = [f for f in contradictions if f.verifier_status == "DOWNGRADED"]
    rejected = [f for f in contradictions if f.verifier_status == "REJECTED"]
    consensus = [f for f in result.findings if f.kind == "CONSENSUS"]
    unique = [f for f in result.findings if f.kind == "UNIQUE"]

    def items(findings, *, with_type=True):
        return [_item(f, result, claims, metas, with_type=with_type) for f in findings]

    sections = []
    if result.takeaways:
        sections.append(Section(
            "Takeaways",
            items=[Item(title=clean(t.text, result.documents))
                   for t in sorted(result.takeaways, key=lambda t: t.rank)],
            numbered=True,
        ))
    sections.append(Section(
        "Contradictions",
        "Where the sources genuinely disagree, after the verifier re-checked each one.",
        items(genuine),
    ))
    if explained:
        sections.append(Section(
            "Explained differences",
            "Apparent clashes the verifier found are explained by timing or by different conditions.",
            items(explained),
        ))
    if consensus:
        sections.append(Section("Where the sources agree", items=items(consensus, with_type=False)))
    if unique:
        sections.append(Section(
            "Only one source says", items=items(unique, with_type=False)
        ))
    if rejected:
        sections.append(Section(
            "False alarms the verifier rejected",
            "The first-pass judge flagged these; a closer reading showed they are not contradictions.",
            items(rejected),
        ))

    stats = []
    total_ms = calls = tokens = 0
    for step in result.trace:
        used = (step.prompt_tokens or 0) + (step.output_tokens or 0)
        total_ms += step.duration_ms or 0
        calls += step.llm_calls
        tokens += used
        stats.append((
            step.agent.value.title(), step.model or "Python only", str(step.llm_calls),
            f"{used:,}" if used else "-",
            f"{(step.duration_ms or 0) / 1000:.1f} s",
        ))
    totals = (f"{len(result.trace)} stages, {calls} model calls, {tokens:,} tokens, "
              f"{total_ms / 1000:.1f} s") if result.trace else ""

    when = (result.completed_at or result.created_at).strftime("%d %B %Y")
    subtitle = f"{len(result.documents)} sources compared · {when}"
    if result.mode == "replay":
        subtitle += " · replay of a recorded run"
    return Outline(
        title=(f"ClashMap report: {result.topic.replace('_', ' ')}" if result.topic
               else "ClashMap report"),
        subtitle=subtitle,
        sources=result.documents,
        summary=clean(result.executive_summary, result.documents),
        sections=sections,
        stats=stats,
        totals=totals,
        warnings=[clean(w, result.documents) for w in result.warnings],
    )


# -- Markdown ------------------------------------------------------------------


def _md_escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def to_markdown(result: AnalysisResult) -> str:
    o = build_outline(result)
    out = [f"# {o.title}", "", f"_{o.subtitle}_", ""]
    out += ["## Sources", "", "| Source | Published | File |", "|---|---|---|"]
    for m in o.sources:
        out.append(
            f"| {_md_escape_cell(source_name(m, m.doc_id))} | {m.published or 'not stated'} "
            f"| {_md_escape_cell(m.filename or m.doc_id)} |"
        )
    out.append("")
    if o.warnings:
        out += ["> **Read with care:** " + " ".join(o.warnings), ""]
    if o.summary:
        out += ["## Summary", "", o.summary, ""]
    for section in o.sections:
        out += [f"## {section.heading}", ""]
        if section.intro:
            out += [section.intro, ""]
        if not section.items:
            out += ["None found.", ""]
        for n, item in enumerate(section.items, 1):
            if section.numbered:
                out.append(f"{n}. {item.title}")
                continue
            out += [f"### {item.title}", ""]
            if item.meta:
                out += [f"_{item.meta}_", ""]
            if item.body:
                out += [item.body, ""]
            if item.steps:
                out += ["**How the verifier decided:**", ""]
                out += [f"{i}. {s}" for i, s in enumerate(item.steps, 1)] + [""]
            for q in item.quotes:
                dated = f", {q.published}" if q.published else ""
                out += [f"> \"{q.text}\"", f"> — {q.source}{dated}, paragraph {q.paragraph + 1}", ""]
        if section.numbered:
            out.append("")
    if o.stats:
        out += ["## How this was produced", "",
                "| Agent | Model | Model calls | Tokens | Time |", "|---|---|---|---|---|"]
        out += [f"| {' | '.join(row)} |" for row in o.stats]
        out += ["", f"Total: {o.totals}.", ""]
    out += ["---", "Generated by ClashMap."]
    return "\n".join(out).rstrip() + "\n"


# -- printable HTML --------------------------------------------------------------

_CSS = """
:root{--ink:#101418;--pencil:#5d6670;--rule:#e4e6e9;--wash:#f4f5f7;--brand:#0b6e72;--clash:#d92d20;--agree:#16875a}
*{box-sizing:border-box}
body{margin:0;font:15px/1.6 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);background:#fff}
main{max-width:780px;margin:0 auto;padding:48px 32px 64px}
.bar{display:flex;gap:8px;justify-content:flex-end;margin-bottom:24px}
.bar button{font:600 14px/1 inherit;padding:10px 16px;border-radius:8px;border:1px solid var(--rule);background:#fff;cursor:pointer}
.bar button.primary{background:var(--brand);border-color:var(--brand);color:#fff}
.brand{font-weight:800;letter-spacing:-.01em;color:var(--brand);font-size:13px;text-transform:uppercase}
h1{font-size:30px;line-height:1.2;letter-spacing:-.02em;margin:6px 0 4px}
.sub{color:var(--pencil);margin:0 0 28px}
h2{font-size:19px;margin:36px 0 10px;padding-bottom:6px;border-bottom:2px solid var(--ink)}
h3{font-size:16px;margin:0 0 2px}
.intro{color:var(--pencil);margin:0 0 12px}
.item{padding:14px 0;border-bottom:1px solid var(--rule);break-inside:avoid}
.meta{color:var(--pencil);font-size:13px;margin:0 0 6px}
.meta.CONFIRMED,.meta.NOT_CHECKED{color:var(--clash)}
.meta.DOWNGRADED{color:#2f6fb0}
.steps{margin:8px 0;padding:10px 14px 10px 32px;background:#0b6e720a;border:1px solid #0b6e7240;border-radius:8px;font-size:14px}
.steps b{display:block;margin-left:-18px;color:var(--brand);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
blockquote{margin:8px 0;padding:6px 12px;border-left:3px solid var(--rule);background:var(--wash);font-size:14px}
blockquote cite{display:block;color:var(--pencil);font-style:normal;font-size:12px;margin-top:2px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--rule)}
th{color:var(--pencil);font-weight:600}
.warn{padding:10px 14px;border-radius:8px;background:#fff7d6;border:1px solid #f0d36b;font-size:14px}
footer{margin-top:40px;color:var(--pencil);font-size:12px}
@media print{.bar{display:none}main{padding:0}h2{break-after:avoid}@page{margin:18mm 16mm}}
"""


def to_html(result: AnalysisResult) -> str:
    o = build_outline(result)
    e = html.escape
    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>{e(o.title)}</title><style>{_CSS}</style></head><body><main>",
        "<div class='bar'><button onclick='history.length>1?history.back():window.close()'>Back</button>"
        "<button class='primary' onclick='window.print()'>Save as PDF</button></div>",
        f"<div class='brand'>ClashMap report</div><h1>{e(_heading(o.title))}</h1>",
        f"<p class='sub'>{e(o.subtitle)}</p>",
    ]
    if o.warnings:
        parts.append(f"<p class='warn'><b>Read with care:</b> {e(' '.join(o.warnings))}</p>")
    parts.append("<h2>Sources</h2><table><tr><th>Source</th><th>Published</th><th>File</th></tr>")
    for m in o.sources:
        parts.append(
            f"<tr><td>{e(source_name(m, m.doc_id))}</td><td>{e(m.published or 'not stated')}</td>"
            f"<td>{e(m.filename or m.doc_id)}</td></tr>"
        )
    parts.append("</table>")
    if o.summary:
        parts.append(f"<h2>Summary</h2><p>{e(o.summary)}</p>")
    statuses = {f.subject[:1].upper() + f.subject[1:]: f.verifier_status for f in result.findings}
    for section in o.sections:
        parts.append(f"<h2>{e(section.heading)}</h2>")
        if section.intro:
            parts.append(f"<p class='intro'>{e(section.intro)}</p>")
        if not section.items:
            parts.append("<p class='intro'>None found.</p>")
        if section.numbered:
            parts.append("<ol>" + "".join(f"<li>{e(i.title)}</li>" for i in section.items) + "</ol>")
            continue
        for item in section.items:
            status = statuses.get(item.title, "") if section.heading != "Where the sources agree" else ""
            parts.append(f"<div class='item'><h3>{e(item.title)}</h3>")
            if item.meta:
                parts.append(f"<p class='meta {e(status)}'>{e(item.meta)}</p>")
            if item.body:
                parts.append(f"<p>{e(item.body)}</p>")
            if item.steps:
                parts.append("<ol class='steps'><b>How the verifier decided</b>"
                             + "".join(f"<li>{e(s)}</li>" for s in item.steps) + "</ol>")
            for q in item.quotes:
                dated = f", {q.published}" if q.published else ""
                parts.append(
                    f"<blockquote>“{e(q.text)}”<cite>{e(q.source)}{e(dated)}, "
                    f"paragraph {q.paragraph + 1}</cite></blockquote>"
                )
            parts.append("</div>")
    if o.stats:
        parts.append("<h2>How this was produced</h2><table><tr><th>Agent</th><th>Model</th>"
                     "<th>Model calls</th><th>Tokens</th><th>Time</th></tr>")
        parts += ["<tr>" + "".join(f"<td>{e(c)}</td>" for c in row) + "</tr>" for row in o.stats]
        parts.append(f"</table><p class='intro'>Total: {e(o.totals)}.</p>")
    parts.append("<footer>Generated by ClashMap. Every quote links back to a paragraph of its source.</footer>")
    parts.append("<script>if(new URLSearchParams(location.search).has('print'))"
                 "addEventListener('load',()=>setTimeout(()=>print(),300))</script>")
    parts.append("</main></body></html>")
    return "".join(parts)


def _heading(title: str) -> str:
    name = title.removeprefix("ClashMap report: ").removeprefix("ClashMap report")
    return (name[:1].upper() + name[1:]) if name else "Source comparison"


_WORD = re.compile(r"[A-Za-z][A-Za-z0-9'\-]*")


def display_subject(subject: str, texts: list[str]) -> str:
    """Subjects are lower-cased for matching; give them back their capitals.

    A word takes the casing the sources themselves use for it ("lfp" -> "LFP",
    "ev" -> "EV", "china" -> "China"), counted only where the capital is not
    just the start of a sentence. The first letter is then capitalised.
    """
    forms: dict[str, Counter] = {}
    for text in texts:
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            for i, word in enumerate(_WORD.findall(sentence)):
                if word.islower():
                    continue
                acronym = word.isupper() and len(word) > 1
                if i == 0 and not acronym:
                    continue
                forms.setdefault(word.lower(), Counter())[word] += 1
    words = [
        forms[w.lower()].most_common(1)[0][0] if w.lower() in forms else w
        for w in subject.split(" ")
    ]
    out = " ".join(words)
    return out[:1].upper() + out[1:]

