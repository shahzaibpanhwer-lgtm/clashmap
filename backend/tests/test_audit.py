"""The strict quote checker behind the baseline eval and "Check an AI answer"."""

from backend.audit.quotes import audit, check_quote, extract_quotes
from backend.ingest.parsers import build_document

HALDEN = build_document(
    "# EV outlook\n\n**Halden Research**\n\n"
    "Battery pack prices will fall to $92/kWh in 2027.\n\n"
    "The main bottleneck for adoption is charging infrastructure, not batteries. "
    "Separately, sodium-ion cells will reach small cars.",
    doc_id="halden",
    source_name="Halden Research",
    filename="halden_ev.md",
)
CORVEX = build_document(
    "# Battery view\n\n**Corvex Capital**\n\n"
    "Battery pack prices will fall to $78/kWh in 2027, helped by LFP.",
    doc_id="corvex",
    source_name="Corvex Capital",
    filename="corvex.md",
)
DOCS = [HALDEN, CORVEX]


def test_exact_quote_ignores_case_and_curly_quotes():
    check = check_quote("battery pack prices will fall to $92/kWh", DOCS, "halden")
    assert check.status == "exact"
    assert check.found_doc == "halden"
    assert check.verbatim


def test_quote_from_the_other_source_is_wrong_source():
    check = check_quote("will fall to $78/kWh in 2027", DOCS, "halden")
    assert check.status == "wrong_source"
    assert check.found_doc == "corvex"


def test_ellipsis_parts_must_appear_in_order_in_one_paragraph():
    ok = check_quote("The main bottleneck ... not batteries", DOCS, "halden")
    assert ok.status == "exact"
    reversed_order = check_quote("not batteries ... The main bottleneck", DOCS, "halden")
    assert reversed_order.status != "exact"


def test_reworded_quote_is_close_with_the_real_sentence():
    check = check_quote("The main bottleneck for adoption is charging, not the batteries.", DOCS, "halden")
    assert check.status == "close"
    assert check.source_text.startswith("The main bottleneck for adoption")
    assert not check.verbatim


def test_invented_quote_is_not_found():
    check = check_quote("Solid-state cells will dominate premium SUVs by 2026", DOCS, "halden")
    assert check.status == "not_found"
    assert check.found_doc is None


def test_extract_quotes_attributes_by_source_name_on_the_line():
    answer = (
        '| Halden | "Battery pack prices will fall to $92/kWh in 2027" |\n'
        'Corvex says "Battery pack prices will fall to $78/kWh in 2027".\n'
        "Halden adds:\n"
        '"The main bottleneck for adoption is charging infrastructure"\n'
        'Too short: "19 million" is ignored.'
    )
    quotes = extract_quotes(answer, DOCS)
    assert quotes == [
        ("Battery pack prices will fall to $92/kWh in 2027", "halden"),
        ("Battery pack prices will fall to $78/kWh in 2027", "corvex"),
        ("The main bottleneck for adoption is charging infrastructure", "halden"),
    ]
    summary = audit(quotes, DOCS)
    assert summary.total == 3 and summary.exact == 3 and summary.not_exact == 0


def test_extract_quotes_leaves_source_open_when_a_line_names_both():
    answer = 'Halden and Corvex disagree: "Battery pack prices will fall to $92/kWh"'
    assert extract_quotes(answer, DOCS) == [("Battery pack prices will fall to $92/kWh", None)]
