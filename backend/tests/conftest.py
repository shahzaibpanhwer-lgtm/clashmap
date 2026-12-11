"""Shared test fixtures."""

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


def build_pdf(lines: list[str], *, content: str | None = None) -> bytes:
    """Build a minimal single-page PDF containing ``lines`` of real text.

    Hand-rolled so the PDF ingest path is covered by an actual PDF rather than
    a mock, without pulling in a PDF-authoring dependency. An empty string in
    ``lines`` leaves a blank line (a paragraph gap); ``content`` replaces the
    page's whole content stream, e.g. to place two columns.
    """
    content = content or (
        "BT /F1 12 Tf 72 720 Td 16 TL\n"
        + "\n".join(f"({line}) Tj T*" for line in lines)
        + "\nET"
    )
    stream = content.encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n" % len(stream) + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj" % i + body + b"endobj\n"

    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref_at,
    )
    return bytes(out)


@pytest.fixture
def sample_pdf() -> bytes:
    return build_pdf(
        [
            "Gold will average $3,450/oz in 2027.",
            "Central banks added 1,180 tonnes last year.",
        ]
    )


@pytest.fixture(autouse=True)
def _unlimited_rate_limiter(monkeypatch):
    """The real limiter is process-wide and paces calls to free-tier quotas.

    Tests call fake models many times a second; they must never block on it.
    """
    from backend.llm import ratelimit

    monkeypatch.setattr(ratelimit, "_shared", ratelimit.RateLimiter({}, default=None))


@pytest.fixture(autouse=True)
def _fresh_quota_state():
    """Exhausted-model memory is process-wide; no test may leak it to another."""
    from backend.llm.provider import reset_exhausted

    reset_exhausted()
    yield
    reset_exhausted()
