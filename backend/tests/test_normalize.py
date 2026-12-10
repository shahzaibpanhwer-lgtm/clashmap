"""Tests for deterministic numeric/unit normalization.

This is the layer that has to be right for NUMERIC findings to be trustworthy,
so it gets the densest tests in the project.
"""

import math

import pytest

from backend.ingest.normalize import (
    Quantity,
    compare,
    compare_texts,
    parse_quantities,
    parse_quantity,
    relative_gap,
)


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("$3,450/oz", 3450.0, "usd_per_oz"),
        ("$2,900/oz", 2900.0, "usd_per_oz"),
        ("3,650 tonnes", 3650.0, "tonne"),
        ("3.35kt", 3350.0, "tonne"),
        ("1,180 tonnes", 1180.0, "tonne"),
        ("1.18kt", 1180.0, "tonne"),
        ("4.25%", 4.25, "percent"),
        ("15%", 15.0, "percent"),
        ("90 tonnes", 90.0, "tonne"),
        ("$1.2bn", 1.2e9, "usd"),
        ("250 bps", 2.5, "percent"),
        ("500 kg", 0.5, "tonne"),
        ("60", 60.0, "count"),
    ],
)
def test_parse_quantity(text, value, unit):
    q = parse_quantity(text)
    assert q is not None, f"failed to parse {text!r}"
    assert q.unit == unit
    assert q.value == pytest.approx(value, rel=1e-6)


def test_parse_quantity_handles_prose_context():
    q = parse_quantity("We forecast gold averaging $3,450/oz in 2027")
    assert q is not None
    assert q.unit == "usd_per_oz"
    assert q.value == pytest.approx(3450.0)


def test_parse_quantity_returns_none_without_numbers():
    assert parse_quantity("a mid-single-digit decline") is None
    assert parse_quantity("") is None


def test_parse_quantities_finds_all():
    found = parse_quantities("supply of 3,650 tonnes against demand of 1.18kt")
    assert [q.value for q in found] == [3650.0, 1180.0]


# -- the two cases the whole design hinges on ------------------------------


def test_scale_mismatch_is_agreement_not_contradiction():
    """GT-T3: '1,180 tonnes' and '1.18kt' are the same number written twice.

    If this ever returns DIFFER the pipeline will emit a false contradiction.
    """
    assert compare_texts("1,180 tonnes", "1.18kt") == "AGREE"


def test_genuine_gap_survives_unit_conversion():
    """GT-X4: 3.35kt is 3,350t, which really is 8% below 3,650t."""
    assert compare_texts("3,650 tonnes", "3.35kt") == "DIFFER"


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("$3,450/oz", "$2,900/oz", "DIFFER"),
        ("4.25%", "3.75%", "DIFFER"),
        ("$3,800/oz", "$2,600/oz", "DIFFER"),
        ("1,000 tonnes", "1,010 tonnes", "AGREE"),  # inside 2% tolerance
        ("15%", "90 tonnes", "INCOMPARABLE"),  # different families
        ("$1.2bn", "1,200 tonnes", "INCOMPARABLE"),
    ],
)
def test_compare(a, b, expected):
    assert compare_texts(a, b) == expected


def test_compare_respects_tolerance():
    assert compare_texts("100 tonnes", "104 tonnes", tolerance=0.01) == "DIFFER"
    assert compare_texts("100 tonnes", "104 tonnes", tolerance=0.10) == "AGREE"


def test_compare_with_missing_side_is_incomparable():
    q = parse_quantity("5%")
    assert compare(q, None) == "INCOMPARABLE"
    assert compare(None, None) == "INCOMPARABLE"


def test_bare_counts_only_compare_with_bare_counts():
    assert compare_texts("60", "61") == "AGREE"
    assert compare_texts("60", "60 tonnes") == "INCOMPARABLE"


def test_ounce_to_tonne_conversion():
    """32,150.7 troy oz is almost exactly one tonne."""
    assert compare_texts("1 tonne", "32,150.7 oz", tolerance=0.001) == "AGREE"


def test_price_per_gram_converts_to_price_per_ounce():
    q = parse_quantity("$110/g")
    assert q is not None
    assert q.unit == "usd_per_oz"
    assert q.value == pytest.approx(3421.4, rel=1e-3)


def test_relative_gap_edges():
    assert relative_gap(0.0, 0.0) == 0.0
    assert math.isinf(relative_gap(0.0, 5.0)) is False  # 5 is the denominator
    assert relative_gap(100.0, 50.0) == pytest.approx(0.5)


def test_quantity_is_hashable_and_printable():
    q = Quantity(value=5.0, unit="percent", family="PERCENT", raw="5%")
    assert str(q) == "5 percent"
    assert {q}  # frozen dataclass -> usable in sets
