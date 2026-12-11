# Stress test: semiconductors in 2027 (PDF)

Three **fictional** analyst reports, several pages each, built to test
**coverage**: many findings spread through long documents, some in late
sections and worded differently on each side. The organisations and figures are
invented. Upload all three together.

| File | Source | Published |
|---|---|---|
| `semis_2027_halvorsen.pdf` | Halvorsen Semiconductor Research | 22 Jan 2026 |
| `semis_2027_brightwater.pdf` | Brightwater Technology Equity | 12 May 2026 |
| `semis_2027_orsk.pdf` | Orsk Capital Markets | 17 Sep 2026 |

The answer key (`answer_key.json`) was committed before the documents were
written, and the documents before any system was run on them. The Markdown
sources are in `src/`; `python3 scripts/make_sample_pdfs.py samples/semis_2027`
rebuilds the PDFs.

## What is planted

**10 real contradictions** (should be confirmed):

| Type | Subject | Sides |
|---|---|---|
| NUMERIC | Global semiconductor revenue, 2027 | Halvorsen $870 billion · Brightwater $790 billion |
| DIRECT | DRAM contract prices in 2027 | Halvorsen: keep rising · Orsk: will fall |
| NUMERIC | AI accelerator shipments, 2027 | Brightwater 6.5 million · Orsk 4.2 million |
| DIRECT | High-volume 2nm production | Halvorsen: first half of 2027 · Brightwater: not before 2028 |
| NUMERIC | Wafer fab equipment spending, 2027 | Halvorsen $135 billion · Orsk $112 billion |
| DIRECT | Smartphone shipments in 2027 | Brightwater: decline · Orsk: grow |
| NUMERIC | Mature-node utilisation, 2027 | Halvorsen 72% · Orsk 88% ("loading at 28nm and above") |
| DIRECT | Automotive chip demand in 2027 | Halvorsen: recover · Brightwater: stay weak |
| NUMERIC | HBM revenue, 2027 | Brightwater $58 billion · Orsk $41 billion |
| DIRECT | US export controls on chipmaking tools, 2027 | Halvorsen: tighten further · Orsk: be eased |

**5 traps** (should not be shown as contradictions):

| Type | Subject | Why it isn't a contradiction |
|---|---|---|
| CONDITIONAL | PC shipments in 2027 | +6% if the Windows refresh extends vs -4% if it is exhausted |
| TEMPORAL | NAND prices over 2026 | Orsk's -5% explicitly revises its own January +15% |
| SCALE | Memory market, 2026 | $240 billion and $0.24 trillion are the same number |
| TEMPORAL | Hyperscaler capital spending | $480 billion is 2026, $560 billion is 2027 |
| CONDITIONAL | US chip prices | +10% under a 25% tariff vs flat with no new tariffs |

**Agreements:** AI infrastructure is the main growth driver (all three);
advanced packaging is a bottleneck (Halvorsen, Brightwater); analog inventories
have normalised (Brightwater, Orsk); grid connections limit data centres
(Halvorsen, Orsk).

**Only in one source:** gallium export restrictions and RISC-V (Halvorsen),
silicon photonics (Brightwater), back-end assembly in Malaysia (Orsk).

## Testing another assistant

Give it the three PDFs with this prompt, then score its answer against the
tables above (or paste it into ClashMap's *Check an AI answer*):

> Compare these three reports. List every contradiction between them, with the
> exact quote from each side, and type each one DIRECT, NUMERIC, TEMPORAL or
> CONDITIONAL. Separately list apparent contradictions that are not real (a
> later report revising an earlier one, different scenarios, the same number in
> different units, different years). Then list points all or most sources agree
> on, and points only one source makes.

## Measured results (11 Dec 2026)

Both systems on the same model, gemini-3.1-flash-lite. ClashMap: one run of
the pipeline. One prompt: three runs of a single call holding all three reports
and the same type definitions (`python -m backend.eval.run --suite semis_2027
[--baseline]`). Saved results are in `eval_results/runs/`.
`SCORECARD_do_not_upload.pdf` has every item, with a column to score another
assistant.

| | ClashMap | One prompt |
|---|---|---|
| Real contradictions shown | 7 / 10 | 6 / 10 (same 4 missed every run) |
| Traps avoided | 5 / 5 | 5 / 5 |
| Agreements found | 4 / 4 | 1 / 4 |
| Single-source points found | 3 / 4 | 2 / 4 |
| **All planted items** | **19 / 23** | **14 / 23** |
| Extra cards scored as false alarms | 1 (the 2nm clash again, quoted from the conclusions) | 0 |
| Quotes exactly in the source | 115 / 115 | 16 / 16 |
| Cost | ~120k tokens, 7 min | ~9k tokens, 5 s |

ClashMap's judge flagged 8 of the 10 contradictions. Its verifier then marked
automotive demand and export controls as updates over time, because the later
reports give a reason for the change; the key counts both as misses. ClashMap
missed DRAM prices, which the one prompt found.
