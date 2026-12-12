"""Which of ClashMap's findings does another AI's answer mention?

The quote check (``answer.py``) asks whether what an answer says is true.
This asks the other question an analyst has: what did it leave out? For each
contradiction ClashMap verified, and each apparent one it explained away, the
answer is searched for a line that talks about the same subject.

Deterministic, like the quote check: a line mentions a finding when it names
two specific words of its subject (not "prices" or "demand"), or the only one
it has plus a generic one, or one of them next to a figure from the finding's
own evidence. An acronym of the subject ("HBM", "WFE") counts as the subject.
The matched line is returned so a person can see why. It is a pointer for a
reader, not a verdict: the line is shown, so a wrong match is easy to spot.
"""

from __future__ import annotations

import re

from backend.audit.answer import CoverageItem, Verdict, _figures_in, _value
from backend.models.schemas import Claim, Finding

#: Words too common in market reports to identify a subject on their own.
_GENERIC = frozenset(
    """price demand supply revenue growth forecast market rate level outlook view global
    total share spending shipment capacity production output volume cost year annual
    average sector industry expected expect new change start""".split()
)
_STOP = frozenset(
    """the and for with from into over under of in on to by at per its their will would
    could should a an as or is be""".split()
)
_WORD = re.compile(r"[a-z0-9][a-z0-9.\-]*[a-z0-9]|[a-z]")


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word


def _skip(token: str) -> bool:
    return token in _STOP or token.replace(".", "").isdigit() or len(token) < 2


def _term(token: str) -> str:
    """A subject or answer word as compared: stemmed, hyphens and dots as spaces."""
    return " ".join(_stem(p) for p in re.split(r"[-.]", token) if p)


def _groups(texts: list[str]) -> tuple[set[str], set[str], set[str]]:
    """(specific terms, generic terms, acronyms) of a finding's subject phrases.

    A hyphenated word is one term ("mature-node" matches "mature nodes" but not
    "mature" alone), so one compound cannot pass for two matching words.
    """
    specific: set[str] = set()
    generic: set[str] = set()
    acronyms: set[str] = set()
    for text in texts:
        tokens = [t for t in _WORD.findall(text.lower()) if not _skip(t)]
        for t in tokens:
            term = _term(t)
            (generic if term in _GENERIC else specific).add(term)
        parts = [p for t in tokens for p in re.split(r"[-.]", t) if p and p[0].isalpha()]
        for n in (2, 3, 4):
            for i in range(len(parts) - n + 1):
                acronyms.add("".join(p[0] for p in parts[i : i + n]))
    return specific, generic, {a for a in acronyms if len(a) >= 3}


#: Short forms answers use for words report subjects spell out.
_SHORT_FORMS = {
    "fed": "federal reserve", "ecb": "european central bank", "us": "united states",
    "u.s": "united states", "uk": "united kingdom", "ev": "electric vehicle",
    "evs": "electric vehicle", "ai": "artificial intelligence", "gdp": "gross domestic product",
}


def _line_terms(line: str) -> set[str]:
    """Every single word and two-word run of a line, as ``_term`` writes them."""
    words = []
    for t in _WORD.findall(line.lower()):
        if t in _SHORT_FORMS:
            words.extend(_SHORT_FORMS[t].split())
        if not _skip(t):
            words.append(_term(t))
    flat = [w for t in words for w in t.split()]
    return set(words) | set(flat) | {f"{a} {b}" for a, b in zip(flat, flat[1:])}


def _verdict(finding: Finding) -> Verdict | None:
    if finding.kind != "CONTRADICTION":
        return None
    if finding.verifier_status == "REJECTED":
        return "rejected"
    if finding.verifier_status == "DOWNGRADED" or finding.contradiction_type in ("TEMPORAL", "CONDITIONAL"):
        return "explained"
    return "confirmed"


def check_coverage(answer: str, findings: list[Finding], claims: list[Claim]) -> list[CoverageItem]:
    """For each contradiction ClashMap judged, the answer line that mentions it, if any."""
    lines = [line.strip() for line in answer.splitlines() if line.strip()]
    # A bullet often continues the heading above it: read each line with the one above.
    windows = [
        (line, _line_terms(line), _line_terms(lines[i - 1]) if i else set(),
         line + " " + (lines[i - 1] if i else ""))
        for i, line in enumerate(lines)
    ]
    by_id = {c.claim_id: c for c in claims}
    out: list[CoverageItem] = []

    for finding in findings:
        verdict = _verdict(finding)
        if verdict is None:
            continue
        subjects = [finding.subject] + [by_id[i].subject for i in finding.claim_ids if i in by_id]
        specific, generic, acronyms = _groups(subjects)
        figures = {_value(m.group("num")) for e in finding.evidence for m in _figures_in(e.quote)}
        hit: str | None = None
        for line, own, above, context in windows:
            terms = own | above
            if not (specific | acronyms) & own:
                continue  # the line above alone does not make this line about it
            named = specific & terms
            figure_hit = bool(figures) and any(
                _value(m.group("num")) in figures for m in _figures_in(context)
            )
            # Two specific words of the subject ("nand" and "contract", not just
            # "contract"), or the one it has plus a generic word, or an
            # acronym of it, or a specific word next to one of its own figures.
            if (
                acronyms & terms
                or len(named) >= 2
                or (len(specific) == 1 and named and generic & terms)
                or (named and figure_hit)
            ):
                hit = line[:240]
                break
        out.append(CoverageItem(
            finding_id=finding.finding_id, subject=finding.subject, verdict=verdict,
            mentioned=hit is not None, line=hit,
        ))
    return out
