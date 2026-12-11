"""Check an AI answer: quotes and figures, attributed from the answer's layout."""

from backend.audit.answer import check_answer
from backend.ingest.sample_data import load_suite

DOCS, _ = load_suite("ev_2027")


def by_text(result, text):
    return next(i for i in result.items if i.text.startswith(text))


def test_table_columns_name_the_source_of_each_cell():
    answer = (
        "| Topic | Halden | Corvex |\n"
        "| --- | --- | --- |\n"
        "| Pack price 2027 | $92/kWh | $78/kWh |\n"
        "| Pack price swapped | $78/kWh | $92/kWh |\n"
    )
    result = check_answer(answer, DOCS)
    statuses = [(i.text, i.named_docs, i.status) for i in result.items]
    assert statuses == [
        ("$92/kWh", ["ev_2027_halden"], "verbatim"),
        ("$78/kWh", ["ev_2027_corvex"], "verbatim"),
        ("$78/kWh", ["ev_2027_halden"], "wrong_source"),
        ("$92/kWh", ["ev_2027_corvex"], "wrong_source"),
    ]
    assert result.counts["wrong_source"] == 2


def test_invented_figure_is_not_found_and_real_one_shows_its_sentence():
    result = check_answer("Northline forecasts 21 million EVs in 2027, and 19 million in its base case.", DOCS)
    assert by_text(result, "21 million").status == "not_found"
    real = by_text(result, "19 million")
    assert real.status == "verbatim" and "19 million" in real.source_text


def test_quotes_reworded_invented_and_misattributed():
    answer = (
        'Halden: "The main bottleneck for adoption is charging infrastructure, not batteries."\n'
        'Northline: "Solid-state batteries will hit mass-market cars by 2027 at the latest."\n'
        'Corvex: "Charging infrastructure remains the main bottleneck for adoption."\n'
        'Halden: "Charging stations will be free for every driver in Europe by next year."\n'
    )
    result = check_answer(answer, DOCS)
    assert by_text(result, "The main bottleneck").status == "verbatim"
    assert by_text(result, "Charging infrastructure remains").status == "wrong_source"
    assert by_text(result, "Charging infrastructure remains").found_doc == "ev_2027_northline"
    assert by_text(result, "Charging stations will be free").status == "not_found"
    reworded = by_text(result, "Solid-state batteries will hit")
    assert reworded.status in ("reworded", "not_found")


def test_line_naming_two_sources_accepts_either():
    result = check_answer("Halden and Corvex differ: $92/kWh against $78/kWh.", DOCS)
    assert [i.status for i in result.items] == ["verbatim", "verbatim"]


def test_dates_years_and_list_markers_are_not_figures():
    answer = "1. Halden (10 February 2026) and Corvex (May 20, 2026) compare 3 reports for 2027."
    assert check_answer(answer, DOCS).items == []


def test_a_figure_inside_a_quote_is_checked_once_as_the_quote():
    result = check_answer('Halden: "Global electric vehicle sales will reach 24 million units in 2027"', DOCS)
    assert [i.kind for i in result.items] == ["quote"]
