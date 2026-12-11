"""Which of ClashMap's contradictions does another AI's answer mention?"""

from backend.audit.coverage import check_coverage
from backend.models.schemas import Claim, EvidenceRef, Finding


def finding(fid, subject, quotes, status="CONFIRMED", ctype="NUMERIC"):
    return Finding(
        finding_id=fid, kind="CONTRADICTION", contradiction_type=ctype, subject=subject,
        evidence=[EvidenceRef(claim_id=f"{fid}{i}", doc_id=f"d{i}", quote=q, paragraph_index=0) for i, q in enumerate(quotes)],
        verifier_status=status,
    )


FINDINGS = [
    finding("hbm", "2027 high-bandwidth memory revenue",
            ["revenue should reach $58 billion", "revenue of $41 billion"]),
    finding("nand", "nand contract price change", ["rise by 15%", "fall by 5%"],
            status="DOWNGRADED", ctype="TEMPORAL"),
    finding("phones", "smartphone shipments", ["will decline in 2027", "will grow in 2027"], ctype="DIRECT"),
    finding("mature", "mature-node utilisation rate in 2027", ["average 72%", "loading of 88%"]),
    finding("fake", "semiconductor inventory levels", ["x"], status="REJECTED"),
]


def by_id(answer):
    return {c.finding_id: c for c in check_coverage(answer, FINDINGS, [])}


def test_an_acronym_or_two_subject_words_count_as_a_mention():
    got = by_id("Key conflicts\n- HBM revenue 2027: $58bn vs $41bn\n- Smartphone shipments: decline vs growth")
    assert got["hbm"].mentioned and "HBM" in got["hbm"].line
    assert got["phones"].mentioned
    assert not got["nand"].mentioned


def test_one_shared_generic_word_is_not_a_mention():
    """"contract prices" is about DRAM here, not NAND: one specific word of a
    two-word subject is not enough."""
    got = by_id('DRAM contract prices will keep rising through 2027, says Halvorsen.')
    assert not got["nand"].mentioned


def test_a_compound_word_is_not_two_words():
    """"mature nodes" alone, in a line about export controls, is not the
    utilisation finding."""
    got = by_id("Orsk expects export controls to ease for equipment used at mature nodes.")
    assert not got["mature"].mentioned
    assert by_id("Mature-node fab utilisation: 72% vs 88%.")["mature"].mentioned


def test_every_judged_contradiction_is_listed_with_its_verdict():
    got = by_id("")
    assert {k: v.verdict for k, v in got.items()} == {
        "hbm": "confirmed", "nand": "explained", "phones": "confirmed",
        "mature": "confirmed", "fake": "rejected",
    }
    assert not any(v.mentioned for v in got.values())


def test_short_forms_count_as_the_words_they_stand_for():
    fed = finding("fed", "federal reserve rate cuts in 2027", ["cut twice", "no rate cuts"], ctype="DIRECT")
    (got,) = check_coverage("2. **Fed rate cuts in 2027**: two cuts vs none.", [fed], [])
    assert got.mentioned
