"""Extractor agent tests, offline against a scripted provider."""

import pytest

from backend.agents.base import RunContext
from backend.agents.extractor import (
    ExtractedClaim,
    ExtractorAgent,
    ExtractorOutput,
    _is_substantive,
    _pick_quantity,
    uncovered_sentences,
)
from backend.models.schemas import Claim
from backend.ingest.parsers import build_document
from backend.models.schemas import AgentName
from backend.tests.fakes import FakeProvider, make_settings, make_step

DOC = build_document(
    """# Outlook

Published: 1 March 2026

Our 2027 average gold price forecast is $2,900/oz. Much of the official-sector story is already priced in.

ETF inflows resumed during 2026 and we expect modest further additions in 2027, though demand is procyclical.

If the dollar index falls below 95, gold could test $3,800/oz. That is not our base case, but it is the risk.
""",
    doc_id="doc_b",
)


def claim(quote: str, paragraph_index: int, **kw) -> ExtractedClaim:
    base = dict(
        text=quote,
        quote=quote,
        paragraph_index=paragraph_index,
        subject="Some Subject",
    )
    base.update(kw)
    return ExtractedClaim(**base)


def run(first_pass: list[ExtractedClaim], gap_pass: list[ExtractedClaim] | None = None):
    calls = {"n": 0}

    def respond(prompt: str) -> ExtractorOutput:
        calls["n"] += 1
        if calls["n"] == 1:
            return ExtractorOutput(claims=first_pass)
        return ExtractorOutput(claims=gap_pass or [])

    provider = FakeProvider({ExtractorOutput: respond})
    tracer, step, manager = make_step(AgentName.EXTRACTOR)
    claims = ExtractorAgent().run(
        DOC, RunContext(provider=provider, settings=make_settings(), step=step)
    )
    manager.__exit__(None, None, None)
    return claims, provider, tracer.snapshot()[0]


PRICE = "Our 2027 average gold price forecast is $2,900/oz"
ETF = "ETF inflows resumed during 2026"
RISK = "If the dollar index falls below 95, gold could test $3,800/oz"


def test_claims_are_grounded_with_offsets():
    claims, _, _ = run([claim(PRICE, 2, value=2900, unit="USD/oz")] + [
        claim(ETF, 3), claim(RISK, 4, value=3800, unit="USD/oz")
    ])
    first = claims[0]
    assert DOC.text[first.char_start : first.char_end] == PRICE
    assert DOC.paragraphs[first.paragraph_index].text.startswith("Our 2027")


def test_ungrounded_quote_is_dropped_and_counted():
    """A quote not in the source is a hallucination; it must not survive."""
    claims, _, step = run(
        [
            claim(PRICE, 2, value=2900, unit="USD/oz"),
            claim("Gold will certainly reach $9,000 next week", 2),
            claim(ETF, 3),
            claim(RISK, 4),
        ]
    )
    assert all("9,000" not in c.quote for c in claims)
    assert step.detail["doc_b_ungrounded"] == 1


def test_quote_is_taken_from_source_not_model_echo():
    """The model's reflowed whitespace must not leak into the evidence."""
    claims, _, _ = run(
        [claim("Our 2027 average   gold price\nforecast is $2,900/oz", 2, value=2900, unit="USD/oz"),
         claim(ETF, 3), claim(RISK, 4)]
    )
    assert claims[0].quote == PRICE


def test_figure_is_the_price_not_the_year():
    """Regression: the first number in this quote is 2027, a year."""
    claims, _, _ = run([claim(PRICE, 2, value=2900, unit="USD/oz"), claim(ETF, 3), claim(RISK, 4)])
    price = next(c for c in claims if c.quote == PRICE)
    assert price.norm_value == pytest.approx(2900)
    assert price.norm_unit == "usd_per_oz"


def test_figure_skips_the_condition_threshold():
    """In the risk scenario, 95 is the dollar threshold; $3,800 is the claim."""
    claims, _, _ = run([claim(PRICE, 2), claim(ETF, 3), claim(RISK, 4, value=3800, unit="USD/oz")])
    risk = next(c for c in claims if c.quote == RISK)
    assert risk.norm_value == pytest.approx(3800)


def test_claim_without_a_figure_gets_no_figure():
    claims, _, _ = run([claim(PRICE, 2), claim(ETF, 3), claim(RISK, 4)])
    etf = next(c for c in claims if c.quote == ETF)
    assert etf.norm_value is None


def test_null_like_strings_become_none_and_subjects_are_canonical():
    claims, _, _ = run(
        [
            claim(PRICE, 2, subject="  2027 Average Gold  PRICE. ", conditions="null", time_ref="N/A"),
            claim(ETF, 3),
            claim(RISK, 4, conditions="If the dollar index falls below 95"),
        ]
    )
    price = next(c for c in claims if c.quote == PRICE)
    assert price.subject == "2027 average gold price"
    assert price.conditions is None and price.time_ref is None
    risk = next(c for c in claims if c.quote == RISK)
    assert risk.conditions == "If the dollar index falls below 95"


def test_gap_pass_recovers_claims_from_skipped_paragraphs():
    """First pass misses the ETF paragraph; the gap pass must recover it."""
    claims, provider, step = run(
        first_pass=[claim(PRICE, 2), claim(RISK, 4)],
        gap_pass=[claim(ETF, 3, subject="etf inflows")],
    )
    assert any(c.quote == ETF for c in claims)
    assert step.detail["doc_b_gap_recovered"] == 1
    gap_prompt = provider.calls_for(ExtractorOutput)[1]
    assert "Paragraph 3:" in gap_prompt and ETF in gap_prompt
    assert PRICE not in gap_prompt  # already quoted by a claim


PRICED_IN = "Much of the official-sector story is already priced in."
BASE_CASE = "That is not our base case, but it is the risk."
ETF_MORE = "we expect modest further additions in 2027, though demand is procyclical"


def test_gap_pass_skipped_when_every_sentence_is_covered():
    _, provider, _ = run(
        [
            claim(PRICE, 2),
            claim(PRICED_IN, 2),
            claim(ETF, 3),
            claim(RISK, 4),
            claim(BASE_CASE, 4),
        ]
    )
    assert len(provider.calls_for(ExtractorOutput)) == 1


def test_gap_pass_rechecks_a_second_point_in_a_covered_paragraph():
    """A paragraph with one claim can still hide a second, unextracted point."""
    claims, provider, step = run(
        first_pass=[claim(PRICE, 2), claim(ETF, 3), claim(RISK, 4)],
        gap_pass=[claim(PRICED_IN, 2, subject="official sector demand")],
    )
    gap_prompt = provider.calls_for(ExtractorOutput)[1]
    assert PRICED_IN in gap_prompt and BASE_CASE in gap_prompt
    # sentences a claim already quotes are not sent again
    assert PRICE not in gap_prompt and RISK not in gap_prompt
    assert any(c.quote == PRICED_IN for c in claims)
    assert step.detail["doc_b_gap_recovered"] == 1


def test_uncovered_sentences_skip_headings_and_quoted_sentences():
    doc = build_document(
        "# Note\n\nRisks\nThe main bottleneck for adoption is charging infrastructure, not batteries. "
        "Separately, sodium-ion batteries will take about 10% of new storage in 2027.\n",
        doc_id="doc_r",
    )
    para = next(p for p in doc.paragraphs if "bottleneck" in p.text)
    start = doc.text.index("Separately")
    taken = Claim(
        claim_id="doc_r_c01", doc_id="doc_r", text="x", quote=doc.text[start:start + 40],
        paragraph_index=para.paragraph_index, char_start=start, char_end=start + 40, subject="sodium-ion",
    )
    gaps = uncovered_sentences(doc, [taken])
    assert gaps == [
        (para.paragraph_index, ["The main bottleneck for adoption is charging infrastructure, not batteries."])
    ]


def test_gap_pass_does_not_duplicate_existing_claims():
    claims, _, _ = run(first_pass=[claim(PRICE, 2), claim(RISK, 4)], gap_pass=[claim(PRICE, 2)])
    assert sum(1 for c in claims if c.quote == PRICE) == 1


def test_claim_ids_are_dense_and_in_document_order():
    claims, _, _ = run(
        first_pass=[claim(RISK, 4), claim(PRICE, 2)],
        gap_pass=[claim(ETF, 3)],
    )
    assert [c.claim_id for c in claims] == ["doc_b_c01", "doc_b_c02", "doc_b_c03"]
    assert [c.paragraph_index for c in claims] == sorted(c.paragraph_index for c in claims)


def test_prompt_numbers_paragraphs_and_fills_metadata():
    prompt = ExtractorAgent.build_prompt(DOC)
    assert "Paragraph 2:\nOur 2027" in prompt
    assert "Published: 1 March 2026" in prompt
    assert "{{" not in prompt


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# Heading", False),
        ("**Aurum Capital Research — Commodities Strategy**", False),
        ("Published: 1 March 2026", False),
        ("ETF inflows resumed during 2026 and we expect modest further additions in 2027.", True),
    ],
)
def test_is_substantive(text, expected):
    assert _is_substantive(text) is expected


def test_a_year_reported_as_the_figure_is_not_a_quantity():
    # Live run: "before 2030" came back as value=2030 and showed as "2,030 count".
    quote = "Solid-state batteries will not appear in mass-market cars before 2030."
    assert _pick_quantity(quote, 2030, None) is None
    # A count that merely equals a year elsewhere is still a count.
    assert _pick_quantity("Sales reach 2,030 units in 2027.", 2030, "units").value == 2030


def test_pick_quantity_falls_back_to_stated_value():
    q = _pick_quantity("expects the Federal Reserve to cut twice in 2027", 2, None)
    assert q is not None and q.value == 2


def test_short_single_sentence_paragraph_is_still_substantive():
    """Regression: an 80-char length cutoff skipped real one-line claims."""
    assert _is_substantive("Indian jewellery demand will weaken in 2027.")


def test_gap_sentences_are_whole_when_pdf_lines_wrap_mid_sentence():
    """PDF text keeps the page's line breaks; the gap pass must see sentences,
    not the fragments between breaks."""
    wrapped = build_document(
        "# Memory\n\nPublished: 22 January 2026\n\n"
        "DRAM contract prices will keep rising through 2027, in our view. Producers have kept capital spending\n"
        "on conventional DRAM low and have shifted wafer capacity toward high-bandwidth memory, which\n"
        "consumes about three times as much wafer area per bit. The result is tight supply of conventional\n"
        "DRAM even though total wafer starts are rising.\n",
        doc_id="h",
    )
    (_, sentences), = uncovered_sentences(wrapped, [])
    assert sentences == [
        "DRAM contract prices will keep rising through 2027, in our view.",
        "Producers have kept capital spending on conventional DRAM low and have shifted wafer "
        "capacity toward high-bandwidth memory, which consumes about three times as much wafer "
        "area per bit.",
        "The result is tight supply of conventional DRAM even though total wafer starts are rising.",
    ]


def test_headings_and_list_items_keep_their_line_breaks():
    from backend.agents.extractor import sentence_spans

    text = "Risks\nUpside risks include a stronger upgrade cycle.\n- Prices will rise in 2027\n- Supply will stay tight in 2027"
    assert [s for _, _, s in sentence_spans(text)] == [
        "Risks",
        "Upside risks include a stronger upgrade cycle.",
        "- Prices will rise in 2027",
        "- Supply will stay tight in 2027",
    ]


def test_gap_batches_hold_whole_paragraphs_within_the_limit():
    from backend.agents.extractor import batch_gaps

    gaps = [(1, ["a", "b", "c"]), (2, ["d", "e"]), (3, ["f"]), (4, ["g", "h", "i", "j"])]
    assert batch_gaps(gaps, 5) == [
        [(1, ["a", "b", "c"]), (2, ["d", "e"])],
        [(3, ["f"]), (4, ["g", "h", "i", "j"])],
    ]
    # A paragraph longer than the limit still goes in one piece.
    assert batch_gaps([(9, list("abcdefg"))], 5) == [[(9, list("abcdefg"))]]
