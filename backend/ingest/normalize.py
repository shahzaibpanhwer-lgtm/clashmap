"""Deterministic numeric and unit normalization.

The brief is explicit that NUMERIC comparison must happen in Python, not in the
model, and this module is why: "1,180 tonnes" and "1.18kt" are the same figure,
while "3,650 tonnes" and "3.35kt" are 8% apart. An LLM asked to eyeball those
gets it wrong often enough to poison the results; a parser does not.

The agents propose, this module disposes.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Literal

Family = Literal["MASS", "CURRENCY", "PERCENT", "PRICE_PER_MASS", "RATIO", "COUNT"]

Comparison = Literal["AGREE", "DIFFER", "INCOMPARABLE"]

# Multipliers for magnitude words/suffixes.
SCALES: dict[str, float] = {
    "k": 1e3,
    "thousand": 1e3,
    "m": 1e6,
    "mn": 1e6,
    "million": 1e6,
    "bn": 1e9,
    "b": 1e9,
    "billion": 1e9,
    "tn": 1e12,
    "trillion": 1e12,
}

# "kt" means kilotonne: it carries both a scale and an implied unit.
COMPOUND_SCALES: dict[str, tuple[float, str]] = {
    "kt": (1e3, "tonne"),
    "mt": (1e6, "tonne"),
}

TROY_OZ_IN_TONNES = 31.1034768e-6

#: unit token -> (family, factor to the family's base unit)
UNITS: dict[str, tuple[Family, float]] = {
    # mass, base = tonne
    "tonne": ("MASS", 1.0),
    "tonnes": ("MASS", 1.0),
    "ton": ("MASS", 1.0),
    "tons": ("MASS", 1.0),
    "t": ("MASS", 1.0),
    "kg": ("MASS", 1e-3),
    "g": ("MASS", 1e-6),
    "oz": ("MASS", TROY_OZ_IN_TONNES),
    "ounce": ("MASS", TROY_OZ_IN_TONNES),
    "ounces": ("MASS", TROY_OZ_IN_TONNES),
    # currency, base = usd
    "usd": ("CURRENCY", 1.0),
    "$": ("CURRENCY", 1.0),
    "dollar": ("CURRENCY", 1.0),
    "dollars": ("CURRENCY", 1.0),
    # percent
    "%": ("PERCENT", 1.0),
    "percent": ("PERCENT", 1.0),
    "pct": ("PERCENT", 1.0),
    "bps": ("PERCENT", 0.01),
    # ratio
    "x": ("RATIO", 1.0),
}

BASE_UNIT: dict[Family, str] = {
    "MASS": "tonne",
    "CURRENCY": "usd",
    "PERCENT": "percent",
    "PRICE_PER_MASS": "usd_per_oz",
    "RATIO": "x",
    "COUNT": "count",
}

#: denominator token -> factor converting usd/<token> into usd/oz.
#: usd per X -> usd per oz scales by (tonnes per oz) / (tonnes per X).
PER_MASS: dict[str, float] = {
    "oz": 1.0,
    "ounce": 1.0,
    "g": TROY_OZ_IN_TONNES / 1e-6,
    "kg": TROY_OZ_IN_TONNES / 1e-3,
    "t": TROY_OZ_IN_TONNES,
    "tonne": TROY_OZ_IN_TONNES,
}

_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"

_SCALE_ALT = "|".join(
    sorted(set(SCALES) | set(COMPOUND_SCALES), key=len, reverse=True)
)
_UNIT_ALT = "|".join(
    sorted((re.escape(u) for u in UNITS if u not in {"$"}), key=len, reverse=True)
)
_PER_ALT = "|".join(sorted(PER_MASS, key=len, reverse=True))

QUANTITY_RE = re.compile(
    rf"""
    (?P<currency>[$€£]|\bUSD\b)?\s*
    (?P<number>{_NUMBER})
    \s*
    (?P<scale>{_SCALE_ALT})?(?![A-Za-z])
    \s*
    (?P<unit>{_UNIT_ALT}|%)?
    (?:\s*(?:/|\s+per\s+)\s*(?P<per>{_PER_ALT})\b)?
    """,
    re.VERBOSE | re.IGNORECASE,
)


@dataclass(frozen=True)
class Quantity:
    """A figure parsed out of text and converted to its family's base unit."""

    value: float
    unit: str
    family: Family
    raw: str

    def __str__(self) -> str:
        return f"{self.value:g} {self.unit}"


def _to_float(number: str) -> float:
    return float(number.replace(",", ""))


def parse_quantity(text: str) -> Quantity | None:
    """Parse the first quantity in ``text``, or None if there isn't one."""
    quantities = parse_quantities(text, limit=1)
    return quantities[0] if quantities else None


def parse_quantities(text: str, *, limit: int | None = None) -> list[Quantity]:
    """Parse every quantity in ``text``, left to right."""
    out: list[Quantity] = []
    if not text:
        return out

    for match in QUANTITY_RE.finditer(text):
        raw = match.group(0).strip()
        number = match.group("number")
        if not number:
            continue

        value = _to_float(number)
        scale_tok = (match.group("scale") or "").lower()
        unit_tok = (match.group("unit") or "").lower()
        per_tok = (match.group("per") or "").lower()
        currency = match.group("currency")

        implied_unit = ""
        if scale_tok in COMPOUND_SCALES:
            multiplier, implied_unit = COMPOUND_SCALES[scale_tok]
        elif scale_tok:
            multiplier = SCALES[scale_tok]
        else:
            multiplier = 1.0
        value *= multiplier

        unit_tok = unit_tok or implied_unit

        quantity = _classify(value, unit_tok, per_tok, currency, raw)
        if quantity is not None:
            out.append(quantity)
            if limit is not None and len(out) >= limit:
                break
    return out


def _classify(
    value: float, unit_tok: str, per_tok: str, currency: str | None, raw: str
) -> Quantity | None:
    # price per mass, e.g. "$3,450/oz"
    if per_tok and (currency or unit_tok in {"usd", "$", "dollar", "dollars"}):
        return Quantity(
            value=value * PER_MASS[per_tok],
            unit=BASE_UNIT["PRICE_PER_MASS"],
            family="PRICE_PER_MASS",
            raw=raw,
        )

    if unit_tok in UNITS:
        family, factor = UNITS[unit_tok]
        return Quantity(
            value=value * factor, unit=BASE_UNIT[family], family=family, raw=raw
        )

    if currency:
        return Quantity(
            value=value, unit=BASE_UNIT["CURRENCY"], family="CURRENCY", raw=raw
        )

    # A bare number: keep it, but only ever comparable with another bare number.
    return Quantity(value=value, unit=BASE_UNIT["COUNT"], family="COUNT", raw=raw)


def relative_gap(a: float, b: float) -> float:
    """Relative difference between two figures, scale-free."""
    denominator = max(abs(a), abs(b))
    if denominator == 0:
        return 0.0 if a == b else math.inf
    return abs(a - b) / denominator


def compare(a: Quantity | None, b: Quantity | None, tolerance: float = 0.02) -> Comparison:
    """Compare two parsed quantities.

    Returns INCOMPARABLE when the figures measure different kinds of thing --
    which is itself a useful signal, because a judge claiming a contradiction
    between a percentage and a tonnage is almost always confused.
    """
    if a is None or b is None:
        return "INCOMPARABLE"
    if a.family != b.family or a.unit != b.unit:
        return "INCOMPARABLE"
    return "AGREE" if relative_gap(a.value, b.value) <= tolerance else "DIFFER"


def compare_texts(a: str, b: str, tolerance: float = 0.02) -> Comparison:
    """Convenience wrapper: parse the leading quantity from each side."""
    return compare(parse_quantity(a), parse_quantity(b), tolerance=tolerance)
