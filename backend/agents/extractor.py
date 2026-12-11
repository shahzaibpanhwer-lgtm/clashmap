"""Extractor agent: one document in, atomic claims out.

Two things happen here that the model is not trusted with:

* **Grounding.** Every quote is re-located in the source text. A quote that
  cannot be found is a hallucination, and the claim is dropped rather than
  carried forward with a broken evidence link.
* **Numeric normalization.** ``norm_value``/``norm_unit`` are computed in
  Python from the quote, never taken from the model's ``value``/``unit``.
"""

from __future__ import annotations

import logging
import re

from pydantic import BaseModel, Field

from backend.agents.base import Agent, RunContext, render_prompt
from backend.ingest.chunker import fold, locate_quote
from backend.ingest.normalize import Quantity, parse_quantities, parse_quantity, relative_gap
from backend.models.schemas import Claim, IngestedDocument

logger = logging.getLogger("clashmap.extractor")


class ExtractedClaim(BaseModel):
    """One claim as the model returns it, before grounding."""

    text: str = Field(description="Normalized, self-contained restatement.")
    quote: str = Field(description="Verbatim span copied from the paragraph.")
    paragraph_index: int = Field(description="Index of the source paragraph.")
    subject: str = Field(description="Canonical noun phrase naming the topic.")
    value: float | None = Field(default=None, description="Bare numeric value.")
    unit: str | None = Field(default=None, description="Unit alone, no number.")
    time_ref: str | None = Field(default=None, description="Period the claim is about.")
    conditions: str | None = Field(
        default=None, description="Explicit stated precondition, else null."
    )
    stance: str | None = Field(default=None, description="positive/negative/neutral.")


class ExtractorOutput(BaseModel):
    claims: list[ExtractedClaim]


class ExtractorAgent(Agent[IngestedDocument, list[Claim]]):
    """Pulls atomic claims out of a single document."""

    name = "extractor"
    model_setting = "extractor_model"

    def run(self, data: IngestedDocument, ctx: RunContext) -> list[Claim]:
        model = self.model_for(ctx)
        ctx.step.set_model(model)

        prompt = self.build_prompt(data)
        result = ctx.provider.generate_structured(
            prompt=prompt, schema=ExtractorOutput, model=model
        )
        ctx.step.record_usage(result.usage)

        claims, dropped = self.ground(result.data.claims, data)

        # Second pass: a sentence no claim quotes is often an oversight rather
        # than a genuinely empty one, and recall here is a hard ceiling on the
        # whole pipeline -- an unextracted claim can never be judged.
        recovered = self.fill_gaps(data, claims, ctx)
        if recovered:
            claims.extend(recovered)
            claims = _renumber(claims, data.meta.doc_id)

        ctx.step.detail(
            **{
                f"{data.meta.doc_id}_claims": len(claims),
                f"{data.meta.doc_id}_gap_recovered": len(recovered),
                f"{data.meta.doc_id}_ungrounded": dropped,
            }
        )
        if dropped:
            logger.warning(
                "%s: dropped %d claim(s) with unlocatable quotes",
                data.meta.doc_id,
                dropped,
            )
        return claims

    # -- gap pass ----------------------------------------------------------

    def fill_gaps(
        self, document: IngestedDocument, claims: list[Claim], ctx: RunContext
    ) -> list[Claim]:
        """Re-ask about substantive sentences that no claim quotes.

        Checking whole paragraphs is not enough: a paragraph that makes two
        points ("charging is the bottleneck. Separately, sodium-ion takes 10%")
        often yields a claim for one of them only, and the other is then never
        compared with anything.
        """
        gaps = uncovered_sentences(document, claims)
        if not gaps:
            return []

        subjects = sorted({c.subject for c in claims})
        model = self.model_for(ctx)
        seen = {fold(c.quote) for c in claims}
        recovered: list[Claim] = []
        # A long PDF can leave 80+ sentences uncovered; asked about all of them
        # at once, the model answered for a sixth and skipped a headline
        # forecast. Small batches keep each sentence in view.
        for batch in batch_gaps(gaps, GAP_BATCH_SENTENCES):
            prompt = render_prompt(
                "extractor_gap.v2",
                existing_subjects="\n".join(f"- {s}" for s in subjects) or "(none)",
                uncovered_paragraphs="\n\n".join(
                    f"Paragraph {index}:\n" + "\n".join(sentences)
                    for index, sentences in batch
                ),
            )
            result = ctx.provider.generate_structured(
                prompt=prompt, schema=ExtractorOutput, model=model
            )
            ctx.step.record_usage(result.usage)
            extra, _ = self.ground(result.data.claims, document)
            for c in extra:
                if fold(c.quote) not in seen:
                    seen.add(fold(c.quote))
                    recovered.append(c)
        return recovered

    # -- prompt ------------------------------------------------------------

    @staticmethod
    def build_prompt(document: IngestedDocument) -> str:
        numbered = "\n\n".join(
            f"Paragraph {p.paragraph_index}:\n{_unwrap(p.text)}" for p in document.paragraphs
        )
        return render_prompt(
            "extractor.v1",
            source_name=document.meta.source_name or document.meta.title,
            published=document.meta.published or "not stated",
            numbered_paragraphs=numbered,
        )

    # -- grounding ---------------------------------------------------------

    @staticmethod
    def ground(
        extracted: list[ExtractedClaim], document: IngestedDocument
    ) -> tuple[list[Claim], int]:
        """Attach offsets and normalized figures; drop ungrounded claims."""
        claims: list[Claim] = []
        dropped = 0

        for i, raw in enumerate(extracted):
            paragraph_index, start, end = locate_quote(
                document.text, raw.quote, document.paragraphs
            )
            if start is None:
                dropped += 1
                continue

            # Trust our own located span over the model's echo of it.
            quote = document.text[start:end]
            norm = _pick_quantity(quote, raw.value, raw.unit)

            claims.append(
                Claim(
                    claim_id=f"{document.meta.doc_id}_c{len(claims) + 1:02d}",
                    doc_id=document.meta.doc_id,
                    text=raw.text.strip(),
                    quote=quote,
                    paragraph_index=(
                        paragraph_index
                        if paragraph_index is not None
                        else raw.paragraph_index
                    ),
                    char_start=start,
                    char_end=end,
                    subject=_canonical(raw.subject),
                    value=raw.value,
                    unit=_clean(raw.unit),
                    time_ref=_clean(raw.time_ref),
                    conditions=_clean(raw.conditions),
                    stance=_clean(raw.stance),
                    norm_value=norm.value if norm else None,
                    norm_unit=norm.unit if norm else None,
                )
            )

        return claims, dropped


#: Lines that carry document structure rather than assertions.
_STRUCTURAL_PREFIXES = ("published", "date:", "as of", "by ", "source:", "author")
#: Fewer words than this cannot make a checkable claim.
_MIN_CLAIM_WORDS = 5


def _is_substantive(text: str) -> bool:
    """True if a paragraph is body prose that ought to contain a claim.

    Judged on structure, not length: a one-sentence paragraph such as "Indian
    jewellery demand will weaken in 2027." is short but entirely substantive,
    and skipping it in the gap pass would silently cost recall.
    """
    stripped = text.strip()
    if stripped.startswith("#"):
        return False
    if stripped.startswith("**") and stripped.endswith("**"):
        return False
    if stripped.lower().startswith(_STRUCTURAL_PREFIXES):
        return False
    return len(stripped.split()) >= _MIN_CLAIM_WORDS


_SENTENCE_END = re.compile(r"(?<=[.!?])[\"\u201d\u2019)]?\s+(?=[A-Z0-9\"\u201c(])")


#: Most uncovered sentences sent to the model in one gap-pass call.
GAP_BATCH_SENTENCES = 20


def batch_gaps(
    gaps: list[tuple[int, list[str]]], limit: int
) -> list[list[tuple[int, list[str]]]]:
    """Group uncovered paragraphs into batches of at most ``limit`` sentences.

    A paragraph is never split, so the model always sees its sentences together.
    """
    batches: list[list[tuple[int, list[str]]]] = []
    current: list[tuple[int, list[str]]] = []
    size = 0
    for index, sentences in gaps:
        if current and size + len(sentences) > limit:
            batches.append(current)
            current, size = [], 0
        current.append((index, sentences))
        size += len(sentences)
    if current:
        batches.append(current)
    return batches


_LIST_MARKER = re.compile(r"\s*(?:[-*\u2022]|\d+[.)])\s")
#: A line at least this long that stops mid-sentence was wrapped by the layout.
_WRAPPED_LINE_CHARS = 60


def _unwrap(text: str) -> str:
    """Turn soft line wraps into spaces, keeping the length (so offsets hold).

    PDF text keeps the page's line breaks, so "DRAM contract prices will keep
    rising. Producers have kept capital spending\non conventional DRAM low"
    would split into fragments, and the gap pass would be shown half-sentences.
    A break is a wrap when the line before it does not end a sentence and the
    next line continues it: it starts in lower case, or the line before is a
    full-width line. Headings and list items keep their breaks.
    """
    lines = text.split("\n")
    out = [lines[0]]
    for before, after in zip(lines, lines[1:]):
        b, a = before.rstrip(), after.lstrip()
        wrapped = (
            b
            and a
            and b[-1] not in ".!?:"
            and not _LIST_MARKER.match(after)
            and not _LIST_MARKER.match(before)
            and (a[0].islower() or len(b) >= _WRAPPED_LINE_CHARS)
        )
        out.append((" " if wrapped else "\n") + after)
    return "".join(out)


def sentence_spans(text: str, offset: int = 0) -> list[tuple[int, int, str]]:
    """Split paragraph text into sentences with document offsets.

    Lines are split first, so a heading line inside a paragraph ("Risks") is a
    unit of its own; each line is then split after ., ! or ? followed by a
    capital or a digit, which keeps "$3.5bn" and "U.S. dollar" in one piece
    most of the time.
    """
    spans: list[tuple[int, int, str]] = []
    line_start = 0
    for line in _unwrap(text).split("\n"):
        cursor = 0
        for match in list(_SENTENCE_END.finditer(line)) + [None]:
            end = match.start() if match else len(line)
            piece = line[cursor:end]
            stripped = piece.strip()
            if stripped:
                lead = len(piece) - len(piece.lstrip())
                start = offset + line_start + cursor + lead
                spans.append((start, start + len(stripped), stripped))
            if match:
                cursor = match.end()
        line_start += len(line) + 1
    return spans


def uncovered_sentences(
    document: IngestedDocument, claims: list[Claim]
) -> list[tuple[int, list[str]]]:
    """Substantive sentences that no claim's quote overlaps, by paragraph."""
    spans_by_paragraph: dict[int, list[tuple[int, int]]] = {}
    for c in claims:
        if c.char_start is not None and c.char_end is not None:
            spans_by_paragraph.setdefault(c.paragraph_index, []).append(
                (c.char_start, c.char_end)
            )

    gaps: list[tuple[int, list[str]]] = []
    for p in document.paragraphs:
        if not _is_substantive(p.text):
            continue
        quoted = spans_by_paragraph.get(p.paragraph_index, [])
        missing = [
            sentence
            for start, end, sentence in sentence_spans(p.text, p.char_start)
            if _is_substantive(sentence)
            and not any(qs < end and start < qe for qs, qe in quoted)
        ]
        if missing:
            gaps.append((p.paragraph_index, missing))
    return gaps


def _renumber(claims: list[Claim], doc_id: str) -> list[Claim]:
    """Keep claim ids dense and in document order after merging passes."""
    ordered = sorted(claims, key=lambda c: (c.paragraph_index, c.char_start or 0))
    for i, claim in enumerate(ordered, 1):
        claim.claim_id = f"{doc_id}_c{i:02d}"
    return ordered


def _looks_like_a_year(quantity: Quantity) -> bool:
    """A bare four-digit number in a plausible year range is a date, not a figure."""
    return (
        quantity.family == "COUNT"
        and quantity.value.is_integer()
        and 1900 <= quantity.value <= 2100
        and "." not in quantity.raw
        and "," not in quantity.raw
    )


def _pick_quantity(
    quote: str, value: float | None, unit: str | None
) -> Quantity | None:
    """Choose which figure in ``quote`` the claim is actually about.

    Taking the first number in the quote is wrong often enough to matter: in
    "Our 2027 average gold price forecast is $2,900/oz" it picks the year, and
    a NUMERIC comparison would then be against 2027 rather than 2900.

    So the model's own ``value``/``unit`` pick the figure, and the quote
    supplies the authoritative parse of it. The model chooses *which* number;
    Python decides what that number *means*.
    """
    stated = (
        parse_quantity(f"{value} {unit or ''}".strip()) if value is not None else None
    )
    found = parse_quantities(quote)
    candidates = [q for q in found if not _looks_like_a_year(q)]

    if stated is None:
        # No figure claimed: do not invent one out of whatever the quote holds.
        return None

    years = {q.value for q in found if _looks_like_a_year(q)}
    if stated.family == "COUNT" and stated.value in years:
        # The model reported a year as the figure ("not before 2030").
        return None

    same_family = [q for q in candidates if q.family == stated.family]
    if same_family:
        best = min(same_family, key=lambda q: relative_gap(q.value, stated.value))
        if relative_gap(best.value, stated.value) <= 0.01:
            return best

    # The quote has no matching figure (e.g. "cut twice"): trust the model's
    # reading, which at least carries the right magnitude.
    return stated


def _clean(value: str | None) -> str | None:
    """Normalize the model's 'absent' spellings to a real None."""
    if value is None:
        return None
    text = value.strip()
    if not text or text.lower() in {"null", "none", "n/a", "na", "-"}:
        return None
    return text


def _canonical(subject: str) -> str:
    """Canonicalize a subject string so alignment can match across documents."""
    return " ".join(subject.lower().split()).strip(" .,;:")
