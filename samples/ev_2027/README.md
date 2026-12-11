# Test set: EV batteries in 2027 (PDF)

Three short, **fictional** analyst notes for trying ClashMap on PDFs. The
organisations and figures are invented. Upload all three together.

| File | Source | Published |
|---|---|---|
| `ev_2027_halden.pdf` | Halden Energy Research | 10 Feb 2026 |
| `ev_2027_corvex.pdf` | Corvex Mobility Insights | 20 May 2026 |
| `ev_2027_northline.pdf` | Northline Markets Advisory | 15 Sep 2026 |

## What is planted

**Real contradictions** (should be confirmed):

| Type | Subject | Sides |
|---|---|---|
| NUMERIC | Battery pack price in 2027 | Halden $92/kWh · Corvex $78/kWh |
| NUMERIC | Global EV sales in 2027 | Halden 24 million · Northline 19 million |
| DIRECT | Solid-state batteries in mass-market cars | Halden: in 2027 · Northline: not before 2030 |
| DIRECT | European EV sales growth in 2027 | Corvex: accelerate · Northline: slow down |

**Traps** (should not be shown as contradictions):

| Type | Subject | Why it isn't a contradiction |
|---|---|---|
| TEMPORAL | Lithium carbonate price, end-2026 | Northline's $11,500/t explicitly revises its earlier $14,000 after new supply |
| CONDITIONAL | China EV sales in 2027 | -10% if subsidies are withdrawn vs +15% if they stay: different conditions |
| SCALE | Global cell capacity, end-2026 | 2.4 TWh and 2,400 GWh are the same number |

**Agreements:** LFP chemistry is gaining share (all three); charging
infrastructure is the main bottleneck (Halden, Northline).

**Only in one source:** sodium-ion storage share (Halden), lithium recycling
recovery rate (Corvex), Indonesian nickel export risk (Northline).

A live run on 11 December 2026 confirmed all four contradictions, explained the
lithium revision as TEMPORAL, read 2.4 TWh = 2,400 GWh as an agreement and
never raised the conditional pair. It found the LFP agreement but listed the
charging bottleneck as single-source.
