# ClashMap

[![CI](https://github.com/shahzaibpanhwer-lgtm/clashmap/actions/workflows/ci.yml/badge.svg)](https://github.com/shahzaibpanhwer-lgtm/clashmap/actions/workflows/ci.yml)

**Multi-source document synthesis & contradiction detection agent.**
S&P Global PS-04 · BuilderSpace Challenge 2026

Upload 2–4 reports on one topic. ClashMap finds where the sources agree, where
they genuinely contradict each other, and what each one uniquely says — with
every claim linked back to the exact sentence it came from.

**Live:** https://clashmap-684311129497.us-central1.run.app

**Demo video:** [docs/clashmap-demo.mp4](docs/clashmap-demo.mp4) (under 3 minutes, with voiceover; how it is made: [DEMO.md](DEMO.md#the-demo-video)).

## For the judges

Everything below opens in the browser; no sign-in needed. The order follows the submission checklist.

| Deliverable | Link |
|---|---|
| 1. Live deployment | **https://clashmap-684311129497.us-central1.run.app** (Google Cloud Run). Press *Watch the recorded run* for an instant demo, or upload 2–4 reports. [Proof of the Cloud Run deployment](docs/evidence/cloud-run/README.md) |
| 2. Source code and sprint history | This repository: [commit history](https://github.com/shahzaibpanhwer-lgtm/clashmap/commits/main), [build phases and status](#status), [CI runs](https://github.com/shahzaibpanhwer-lgtm/clashmap/actions) |
| 3. Architecture diagram | [docs/architecture.png](docs/architecture.png): browser, Cloud Run, the six agents, Gemini, Firestore, Cloud Storage, Secret Manager, CI and deploy |
| 4. Technical and product documentation | This README: [problem and approach](#why-this-isnt-just-prompting), [architecture](#architecture), [Google technologies](#google-technologies-and-what-each-one-does-in-clashmap), [setup guide](#quick-start). Also [DEPLOY.md](DEPLOY.md) (deploy to Google Cloud) and [DEMO.md](DEMO.md) (demo script and Q&A) |
| 5. Google Stitch design | [Stitch project](https://stitch.google.com/projects/9990112356936843441) |
| 6. Google AI Studio proof | [AI Studio usage proof (PDF)](docs/evidence/ClashMap_AI_Studio_proof.pdf): the API key (masked), the prompt and Gemini model each agent uses, a real prompt. Full prompt log: [docs/PROMPTS.md](docs/PROMPTS.md) |
| 7. Demo video (2 min 54 s) | [docs/clashmap-demo.mp4](docs/clashmap-demo.mp4) |
| 8. LinkedIn announcement | https://lnkd.in/p/gv9e--xb |
| Measured results | [ClashMap vs one prompt (PDF)](docs/ClashMap_vs_one_prompt.pdf): same Gemini model, four labelled test sets, every item listed |

### Google technologies, and what each one does in ClashMap

| Technology | What it does here | Code |
|---|---|---|
| **Gemini** (Flash-Lite, Flash) | Five of the six agents: claim extraction, judging, the verifier's second look, the report, and *Ask the sources* | [`backend/llm/provider.py`](backend/llm/provider.py), [`backend/agents/`](backend/agents/) |
| **Gemini embeddings** | The aligner pairs up claims about the same subject before any model compares them | [`backend/agents/aligner.py`](backend/agents/aligner.py) |
| **Google AI Studio** | API keys for local runs and the free-tier path (`GEMINI_BACKEND=api_key`) | [`.env.example`](.env.example), [`backend/scripts/doctor.py`](backend/scripts/doctor.py) |
| **Vertex AI** | Gemini on Google Cloud with the service account, no API key (`GEMINI_BACKEND=vertex`) | [`backend/config.py`](backend/config.py) |
| **Cloud Run** | The API, the six agents and the web app, in one container | [`Dockerfile`](Dockerfile), [`deploy/deploy.sh`](deploy/deploy.sh) |
| **Firestore** | Analyses, findings and the per-agent trace | [`backend/storage/firestore.py`](backend/storage/firestore.py) |
| **Cloud Storage** | Uploaded documents and oversized payloads | [`backend/storage/firestore.py`](backend/storage/firestore.py) |
| **Cloud Tasks** | Queued, retried analysis jobs that cap how many share the Gemini quota | [`backend/app/tasks.py`](backend/app/tasks.py) |
| **Firebase Hosting** | Serves the React app on the CDN and rewrites `/api/**` to Cloud Run | [`firebase.json`](firebase.json) |
| **Secret Manager, Cloud Build** | Keeps the API key out of the image; builds the container | [`deploy/deploy.sh`](deploy/deploy.sh) |
| **Agent Development Kit** | The same six agents as an ADK `SequentialAgent` | [`backend/adk/`](backend/adk/) |

### Team

| Member | Role | Contribution |
|---|---|---|
| **Shahzaib Panhwer** | Team lead, backend | The six-agent pipeline, FastAPI, Gemini integration, evaluation harness, Google Cloud deployment |
| **Muhammad Daniyal** | Frontend | The React web app, live Gemini setup and diagnostics |
| **Areej Shahbaz** | Testing and UI | Testing, UI design and review |

---

## Why this isn't just prompting

Ask an LLM "do these documents contradict each other?" and it will say yes far
too often. It flags updated forecasts as disagreements, treats scenarios with
different stated conditions as clashes, and cannot reliably tell `1,180 tonnes`
from `1.18kt`. Three design decisions address that directly.

**1. A verifier that can overrule the judge.** Every candidate contradiction is
re-examined by a separate agent that runs on a stronger model, sees the full
surrounding paragraphs rather than the bare claim, and is prompted to look for
reasons to reject. It returns `CONFIRMED`, `REJECTED` or `DOWNGRADED`. When it
is unsure, it decides for itself to take a second, wider look before ruling.
The UI shows what it threw out and why — the rejection count is the headline
number.

**2. A contradiction taxonomy.** Every finding is typed, because the four types
mean different things to an analyst:

| Type | Meaning | Really a contradiction? |
|---|---|---|
| `DIRECT` | Opposite claims — "prices rise" vs "prices fall" | Yes |
| `NUMERIC` | Different figures for the same quantity | Yes, once units are normalized |
| `TEMPORAL` | Different time frames, or an older vs newer statement | Usually an **update** |
| `CONDITIONAL` | Both hold under different stated conditions | **No** — downgraded or rejected |

**3. Evidence-first.** Every claim carries its exact quote plus document id,
paragraph index and character offsets, so the UI can show both sides in
context. A quote that cannot be located in its source document is treated as a
hallucination and dropped.

### Numbers are compared in Python, not by the model

The single highest-value piece of determinism in the system. `backend/ingest/normalize.py`
parses figures into `(value, canonical_unit)` and compares them with tolerance:

```
1,180 tonnes  vs  1.18kt   →  AGREE      (same number, two notations)
3,650 tonnes  vs  3.35kt   →  DIFFER     (8.2% apart — a real disagreement)
15%           vs  90 tonnes →  INCOMPARABLE
```

The agents propose; this module disposes.

---

## Architecture

![ClashMap architecture: browser, Cloud Run container with FastAPI, job runner and the six agents, Gemini via Google AI Studio, Secret Manager, Firestore, Cloud Storage, and the build and deploy path](docs/architecture.png)

The agent pipeline in detail:

```mermaid
flowchart LR
    U[Upload 2-4 docs] --> I[Ingest]
    I -->|paragraphs + offsets| E[Extractor]
    E -->|atomic claims| A[Aligner]
    A -->|candidate groups| J[Judge]
    J -->|candidate findings| V[Verifier]
    V -->|unsure: wider context| V
    V -->|verified findings| R[Reporter]
    R --> O[Summary · matrix · evidence · takeaways]
    O --> Q[Ask the sources<br/>retrieve · answer · check quotes]

    N[normalize.py<br/>deterministic units] -.-> J
    N -.-> V
    T[(Trace)] -.- E & A & J & V & R
```

| Agent | Job | Model lane |
|---|---|---|
| **Ingest** | Parse PDF/TXT/MD/JSON, split into paragraphs with char offsets | — |
| **Extractor** | Pull atomic claims with subject, value, unit, time, conditions, quote | fast |
| **Aligner** | Embed claims, block by similarity, group what's about the same subject | fast + embeddings |
| **Judge** | Per group: `AGREE` / `CONTRADICT` / `UNIQUE`, with type and confidence | fast |
| **Verifier** | Re-check every `CONTRADICT` with full context and a stricter prompt | **strong** |
| **Reporter** | Executive summary, matrix, ranked takeaways — from verified results only | strong |

The verifier differs from the judge on purpose. If it saw the same input as
the judge, agreement would be meaningless:

- **More context.** It reads the surrounding paragraphs, not just the claim.
- **A second look it asks for itself.** If its confidence is below
  `VERIFIER_RECHECK_BELOW` (0.7), or it answers `needs_more_context` and says
  what it cannot see, it re-reads each source with `VERIFIER_WIDE_CONTEXT` (3)
  paragraphs either side of the quote and answers every check again. The steps
  are kept on the finding (`verifier_trail`) and shown in the UI: what it
  leaned towards, what it asked to read, and whether the wider reading changed
  the ruling. The trace counts `context_requests` and `rulings_changed`. When a
  wider window would show nothing new, it does not spend the call.
- **Tools the judge doesn't have.** Plain Python computes the facts: figures
  after unit normalization (and the % gap), stated conditions, which source is
  newer and by how many days, and *revision cues* — update language like
  "following the March cut, we now see…" in the newer claim's own paragraph.
  Matching figures are rejected in code without a model call.
- **A procedure, not a vibe.** The model doesn't pick a status. It answers one
  field per check — same subject? figures equivalent? different conditions?
  does the newer source cite a development the older one predates? different
  periods? can both be true? — and code applies them in a fixed order:

  | First check that fires | Result |
  |---|---|
  | not the same subject, or figures equivalent, or both can be true | `REJECTED` |
  | different stated conditions | `DOWNGRADED` → `CONDITIONAL` |
  | older view predates a development the newer source cites *and* a revision cue is present | `DOWNGRADED` → `TEMPORAL` |
  | different time periods | `DOWNGRADED` → `TEMPORAL` |
  | otherwise | `CONFIRMED` |

  The rule that decided each finding is counted in the trace. This is the fix
  for a real failure: asked for a status directly, the fast model went from
  "the figures differ" to `CONFIRMED` on an outdated forecast, every time.
- **A stronger model**, when quota allows (see model tiers below).

Alignment is blocked rather than quadratic: claims are embedded, each one is
compared only with its top-k nearest neighbours in *other* documents above a
similarity threshold, and the LLM is asked to confirm only the groups that
survive. For 40 claims that's ~60 confirmations instead of 780 blind pairs.

---

## Quick start

Requires Python 3.11+.

```bash
git clone <repo> && cd clashmap
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

```bash
cp .env.example .env
```

Add your Gemini API key to `.env` (get one at https://aistudio.google.com/apikey).

Then confirm the model IDs in `.env` are ones your key can actually serve.
Gemini model names change often, and a key's *quota* varies by billing tier, so
never trust a default:

```bash
python -m backend.scripts.list_models
```

```bash
python -m backend.scripts.smoke
```

`list_models` shows what exists; `smoke` proves each configured model will
actually answer, with structured output and embeddings, and times it. Run both
on the morning of the event.

### A note on model tiers

The committed defaults are chosen to work on a **free-tier** key:

| Lane | Free tier (default) | With billing enabled |
|---|---|---|
| Extractor / Aligner / Judge | `gemini-3.5-flash-lite` | `gemini-4-hydrogen` |
| Verifier / Reporter | `gemini-3.6-flash` | `gemini-4-carbon` |

A free-tier key reports `limit: 0` for the entire Gemini 4 family — not a
transient error, a billing state. Enabling billing widens the capability gap
between judge and verifier, which is the thing the design leans on.

Two traps worth knowing about:

- **`gemini-4-argon` is deprecated** and routes to Carbon from 2026-12-15.
  Don't configure it.
- **Avoid `gemini-3.5-flash` for the verifier.** In our probe it called a
  known-true numeric contradiction ($3,450/oz vs $2,900/oz) *not* a
  contradiction. `gemini-3.6-flash` got it right.
- **Free tier allows `gemini-3.6-flash` only 20 requests a day.** That is
  about two full runs. When a model's *daily* quota is spent the provider
  switches to `MODEL_FALLBACKS` (default `gemini-3.6-flash>gemini-3.5-flash-lite,gemini-3.5-flash-lite>gemini-3.1-flash-lite`)
  for the rest of the process, and the trace records the swap
  (`model_fallback`), so a degraded run is visible, never silent. On the
  labelled corpus the verifier still caught all three traps on the fallback.
  Per-minute limits are handled separately: the pipeline paces itself to
  `MODEL_RPM` and honours the server's `retryDelay`.

```bash
pytest
```

All tests should pass. They run **without** an API key: agents are tested
against a scripted offline provider (`backend/tests/fakes.py`).

### Run the pipeline

```bash
python -m backend.scripts.run
```

Runs the bundled gold sample and prints the claims, the cross-source groups and
the per-agent trace. Use `--files a.pdf b.md` for your own documents,
`--stop-after extractor` to see just the claims, `--save out.json` to keep the
full result.

### Run the API

```bash
uvicorn backend.app.main:app --reload --port 8000
```

Interactive docs at <http://localhost:8000/docs>. Everything lives under `/api`:

| Method | Path | What it does |
|---|---|---|
| `GET` | `/api/health` | Storage backend, whether a key is configured, model per agent |
| `GET` | `/api/samples` | Bundled sample topics, and whether a recorded replay exists |
| `POST` | `/api/analyses` | Upload 2–4 files (`files=@a.pdf`, `.md`, `.txt`, `.json`) → `202` + id |
| `POST` | `/api/analyses/sample/{topic}?mode=live\|replay` | Analyse a bundled sample → `202` + id |
| `GET` | `/api/analyses` | Recent analyses, newest first, with finding counts |
| `GET` | `/api/analyses/{id}` | The full result. Poll it: it updates as each agent starts and ends |
| `GET` | `/api/analyses/{id}/trace` | Just the per-agent trace |
| `GET` | `/api/analyses/{id}/documents[/{doc_id}]` | Parsed text + paragraph offsets, for the evidence view |

```bash
curl -X POST localhost:8000/api/analyses/sample/gold_2027              # live, ~3-5 min
curl -X POST "localhost:8000/api/analyses/sample/gold_2027?mode=replay" # recorded, ~12 s
curl -X POST localhost:8000/api/analyses -F files=@a.pdf -F files=@b.md
curl localhost:8000/api/analyses/<id>
```

Analyses run in the background, at most `MAX_PARALLEL_ANALYSES` at once (the
free-tier quota is shared, so more would only make each slower). Results are
stored under `.data/` (`STORAGE_BACKEND=local`).

### Run the web app

With the API running on port 8000, in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. Vite proxies `/api` to the API (set
`CLASHMAP_API` to point it elsewhere). From the start page, either **Watch
recorded run** (~12 s, no quota used) or **Run live**, or drop 2–4 of your own
documents. The analysis opens as an analyst's workspace: a sidebar of sections
with their counts (the sources and the four types below it), the verifier's
headline and four figures across the top (genuine contradictions, explained,
rejected, agreements; each opens its section), and one section at a time:

- **Overview** — the six agents lighting up as each starts and ends (calls,
  self-corrections, quota waits, model fallbacks), the clash map, and the brief:
  executive summary plus ranked takeaways, each linking to its evidence.
- **Contradictions / Explained / Rejected** — the candidates as a list beside
  the selected one: type (DIRECT / NUMERIC / TEMPORAL / CONDITIONAL), the
  verifier's stamp, confidence, its reason, and each source's paragraph side by
  side with the quote highlighted, paragraph number, character offsets and the
  surrounding paragraphs on demand. While the verifier works, candidates show
  as *Being checked*, then move to their ruling.
- **Agreements**, **One source only** (grouped by source), **Who says what**
  (the matrix; single-source subjects hidden until asked for) and **Agents &
  trace** (what each agent does, and the per-agent trace table).

The section and the selected finding are kept in the URL
(`#/a/<id>/contradictions/<finding>`), so the back button works and a link opens
exactly that finding. On a phone the sidebar becomes a scrolling tab strip.

The design reads like an analyst's marked-up working paper: black ink on white,
**highlighter yellow** on every quoted passage, **red** where sources truly
clash, **steel blue** where a clash was explained away. The signature graphic
is the **clash map**: sources on a time axis (oldest left), each contradiction
an arc above it, each agreement an arc below. Arcs being checked march like a
pen hovering; when the verifier rules they redraw solid red or fade to a dotted
steel line.
Motion respects the system's reduced-motion setting.

```bash
cd frontend && npm test        # logic tests (Vitest)
cd frontend && npm run build   # typecheck + production build into frontend/dist
```

### Replay: demo insurance

A live run depends on Gemini's free tier, which can be out of quota or
returning 503s at exactly the wrong moment. `mode=replay` re-plays a **real
recorded run** stage by stage in about `REPLAY_SECONDS`: each agent shows as
running and then finishes, and findings appear as the judge left them before
the verifier changes them. A replay is always labelled (`mode: "replay"`,
`replay_of: <recorded id>`) and keeps the run's measured durations; it is
never passed off as live.

**Ask the sources.** After a run, an analyst can ask a question in plain words
(`POST /api/analyses/{id}/ask`). A small retrieve-answer-check loop
([`backend/agents/ask.py`](backend/agents/ask.py)) answers it:

1. **Retrieve.** The question and every paragraph are embedded with Gemini
   embeddings; the closest paragraphs are kept, at least one from each source,
   so a comparison question sees every side. Paragraph vectors are cached per
   analysis, so a follow-up question costs one embedding.
2. **Answer** from those excerpts only, with the verifier's rulings on the
   subjects they touch, so the answer cannot contradict the analysis.
3. **Check every citation in code.** Each quote must appear word for word in
   the paragraph it cites (one found elsewhere in the same source is
   re-pointed). If any does not, the model is told which and answers again;
   quotes that still fail are dropped and counted, never shown as evidence.

It runs on `ASK_MODEL` (Flash-Lite by default), so questions do not spend the
verifier's quota. A typical answer takes under 10 seconds.

**Running on ADK.** The same six agents also run on Google's Agent
Development Kit. [`backend/adk/agents.py`](backend/adk/agents.py) wraps each
stage as an ADK `BaseAgent` that reads the analysis from the ADK session
state, runs the unchanged stage, and writes the result back as a
`state_delta`; a `SequentialAgent` chains them. Nothing is rewritten, and
[`test_adk.py`](backend/tests/test_adk.py) checks that ADK and the web
service reach the same findings. To try it in ADK's developer UI:

```bash
pip install -e ".[adk]"
```

```bash
adk web backend/adk
```

Then pick `clashmap` and send a sample topic such as `gold_2027` (this is a
live run and calls Gemini).

**Export.** A finished analysis downloads as Markdown
(`GET /api/analyses/{id}/report.md`) or opens as a print-ready page
(`/report.html`, **Save as PDF** in the browser). Both are built from one
outline: sources, summary, ranked takeaways, contradictions with their quotes
and paragraph numbers, explained differences, agreements, the false alarms the
verifier rejected and why, and the per-agent model calls, tokens and time.

```bash
python -m backend.scripts.record_demo                       # run live, check, save
python -m backend.scripts.record_demo --from-analysis <id>  # record a stored run
python -m backend.scripts.record_demo --from-analysis <id> --redo-report
```

A recording is refused unless the run completed with no warnings and, on the
labelled sample, kept every true contradiction and caught every trap.
`--redo-report` re-runs only the reporter (useful when it fell back after a
503). The committed recording is at `backend/demo/recordings/gold_2027.json`.

---

## Deploy to Google Cloud

One container serves the web app and the API from the same origin. In the
cloud it keeps its state in Firestore, so any instance can answer a poll.

```
browser ──> Firebase Hosting (CDN: the built web app)
              └─ /api/** rewrite ──> Cloud Run: FastAPI + agents ──> Gemini on Vertex AI
                                        │                              (generation + embeddings)
                                        ├─ Cloud Tasks: queue of analyses, calls back
                                        │  /api/internal/run/{id} with a signed token
                                        ├─ Firestore: summaries, results, parsed documents
                                        └─ Cloud Storage: raw uploads, oversized payloads
```

Step-by-step, from a browser with Google Cloud Shell: [DEPLOY.md](DEPLOY.md).

Gemini runs on **Vertex AI**: Cloud Run's service account signs in, so there
is no API key anywhere to store, rotate or leak. Locally, or to use an AI
Studio key in the cloud, set `GEMINI_BACKEND=api_key` (the key then lives in
Secret Manager).

You need a Google Cloud project with **billing linked**: Cloud Run requires
it. A hackathon demo stays within the free monthly allowances of Cloud Run,
Firestore and Cloud Storage; Gemini calls on Vertex AI are billed per token. Set a budget alert in
the Billing console to be sure. Then, from the repository root:

```bash
gcloud auth login
```

```bash
PROJECT=your-project-id ./deploy/deploy.sh
```

[`deploy/deploy.sh`](deploy/deploy.sh) is safe to run again. It:

1. enables the APIs (Vertex AI included) and creates the Firestore database
   and a private bucket;
2. creates a service account that can only call Vertex AI, use Firestore and
   that one bucket;
3. with `GEMINI_BACKEND=api_key` instead, asks for your Gemini key once, with
   the input hidden, and keeps it in Secret Manager (never in an image, a file
   or an environment variable you can read in the console);
4. builds the [Dockerfile](Dockerfile) with Cloud Build and deploys it to
   Cloud Run, then checks `/api/health`.

Add `--hosting` to also put Firebase Hosting in front (needs
`npx firebase-tools login` and Firebase enabled on the project). The site is
then at `https://<project>.web.app`, with `/api/**` rewritten to Cloud Run as
set in [`firebase.json`](firebase.json).

Choices worth knowing:

- **A queue, not a thread** (`JOB_QUEUE=cloudtasks`, the deploy default). An
  upload is saved and a Cloud Tasks task is enqueued; Cloud Tasks calls
  `POST /api/internal/run/{id}` on the service with an OIDC token signed as the
  service account, and the analysis runs inside that request on whichever
  instance receives it. The endpoint accepts only that account's tokens, and a
  redelivered task does nothing unless the analysis is still pending. The
  queue's `--max-concurrent-dispatches` (2) caps how many analyses share the
  Gemini quota at once, so Cloud Run itself can scale out (up to 4 instances
  here) for page loads, polls and questions. Code:
  [`backend/app/tasks.py`](backend/app/tasks.py).
- **The deploy ends with a smoke test**: it replays the recorded sample through
  the queue (no Gemini calls) and reports whether it completed.
- **`JOB_QUEUE=thread`** runs analyses in a background thread on one instance
  instead; `--no-cpu-throttling` keeps that thread running after the `POST`
  has returned.
- **Runs that die are reported.** Every saved stage renews a 15-minute
  heartbeat; a run that stops updating is shown as *Interrupted* instead of
  spinning for ever, whichever instance is asked.
- **Firestore layout**: `analyses/{id}` holds only the summary the list needs;
  the result and the parsed documents sit beside it as compressed documents
  (about 4-6x smaller), so listing is cheap and nothing nears the 1 MiB limit.
  Anything still too large goes to Cloud Storage.

Try the container locally (the replay needs no key and no cloud account):

```bash
docker build -t clashmap .
```

```bash
docker run --rm -p 8080:8080 -e STORAGE_BACKEND=local clashmap
```

Then open <http://localhost:8080>.

To run against Firestore from a laptop, install the extras
(`pip install -e ".[gcp]"`), run `gcloud auth application-default login`,
and set `STORAGE_BACKEND=firestore`, `GCP_PROJECT_ID` and `GCS_BUCKET` in
`.env`.

---

## Repository layout

```
backend/
  agents/      extractor · aligner · judge · verifier · reporter
    prompts/   versioned prompt templates (*.md) — tune without touching Python
  app/         FastAPI app, background jobs, replay of recorded runs
  pipeline/    orchestrator + trace logging
  models/      Pydantic schemas (the contract between agents)
  ingest/      parsing, chunking, quote location, unit normalization
  llm/         Gemini provider, retry, self-correction
  storage/     storage interface: local JSON files, or Firestore + Cloud Storage
  demo/        recorded runs for replay
  eval/        scores the pipeline against the answer key
  tests/
    fixtures/  synthetic corpus + answer_key.json
frontend/      React + Vite + TypeScript + Tailwind
  src/pages/   start page (samples, upload, recent) · analysis page
  src/components/  pipeline, finding cards, evidence view, matrix, report
deploy/        deploy.sh: Cloud Run, Vertex AI, Firestore, Cloud Storage
Dockerfile     web app + API in one image
firebase.json  Firebase Hosting, /api/** rewritten to Cloud Run
DEMO.md        five-minute demo script, fallback plan, judge Q&A, video voiceover
samples/       extra test sets, e.g. ev_2027/: three PDFs with an answer key
```

---

## The labelled test set

`backend/tests/fixtures/` holds three synthetic advisor reports on the 2027
gold outlook, plus `answer_key.json` recording 13 expected findings: 4 true
contradictions, 3 traps, 3 consensus points and 3 unique insights.

**The answer key was written before any agent existed.** That ordering is
deliberate — if the corpus were authored after seeing pipeline output, the
prompts would be tuned to fit it and the eval numbers would mean nothing.

The three traps are the interesting part, because each one is a false positive
that naive prompting produces:

| Trap | What it looks like | What it is |
|---|---|---|
| `GT-T1` | `$3,800/oz` vs `$2,600/oz` — a $1,200 gap | Two scenarios, explicitly conditioned on opposite dollar paths |
| `GT-T2` | `4.25%` vs `3.75%` for the same quantity | The newer document says in-line that it supersedes the older |
| `GT-T3` | `1,180 tonnes` vs `1.18kt` | The same number written two ways |

A verifier that confirms any of these is not working.

### Results (live, free tier)

```bash
python -m backend.eval.run --runs 2 --save-dir runs/
python -m backend.eval.run --from-file runs/run_<id>.json   # re-score, no API calls
```

Latest clean live run (11 December 2026, after the time-period merge fix
below, with the verifier on the stronger model):

| | before verifier | after verifier |
|---|---|---|
| Precision | 80% | **100%** |
| Recall (4 true contradictions) | 100% | **100%** |
| False alarms | 1 | **0** |
| Traps caught | — | **3 / 3** |
| Contradiction type correct | | 4 / 4 |

Extraction coverage 96% · consensus 2 / 3 · unique insights 3 / 3. The two
runs before it scored the same after the verifier (73–80% precision before),
with 96–100% extraction coverage and 2–3 / 3 consensus.

Honest footnotes: the second of those two earlier runs first scored 80% after the verifier because one
genuine clash appeared as two cards under two subjects. That was fixed in the
pipeline (contradictions citing the exact same paragraphs are merged), and the
run's candidates were re-verified to get 100%. The answer key was not touched.
In both earlier runs the verifier ran on the fallback model, because the
stronger model's daily quota was spent.

A run in between, uploaded through the web app, lost `GT-X2`: the aligner
put the 2027 Fed clash and the end-2026 rate trap (`GT-T2`) in one group, and
the judge's de-duplication merged them, so the verifier downgraded both as
one timing case. Merges now also require the same time period, in both the
judge and the post-verify step, with regression tests. The next live run
confirmed `GT-X2` as DIRECT, but it ran out of free-tier quota part-way
(Flash-Lite's 500 requests a day), so three groups went unjudged and two
candidates unverified; the run said so in its warnings rather than failing.
The clean run above came after the quota reset.

Run time varies with quota: our live runs took between just over 1 minute
and 7 minutes. The 7-minute run is the one where the verifier got the
stronger model: the free tier allows it only a few requests a minute, and the
run waits for them rather than failing.

---

## ClashMap vs one prompt

The fair question about any agent pipeline is whether one good prompt would do
as well. `backend/eval/baseline.py` is that prompt: every document in one call,
the same type definitions the judge uses, the same model, scored by the same
answer keys (`python -m backend.eval.run --suite <suite> --baseline`). Every
answer key was committed before its documents were written, and the documents
before any system ran on them.

| Suite | Size | ClashMap: all planted items | One prompt: all planted items |
|---|---|---|---|
| `gold_2027` | 3 short reports | **13 / 13** (3 runs) | 12 / 13 (3 runs) |
| `ev_2027` | 3 short PDFs | **12 / 12** (3 runs) | **12 / 12** (3 runs) |
| `copper_2027` | 3 long reports | **13 / 16** (1 run) | 11 / 16 (3 runs) |
| `semis_2027` | 3 long PDFs, 10 contradictions | **21 / 23** (1 run, after fixes; 19 / 23 before) | 14 / 23 (3 runs) |

"Planted items" counts true contradictions kept, traps avoided, agreements
found and single-source points found, averaged over runs. All runs used a
Flash-Lite model for every stage (the free tier's daily limit on the stronger
verifier model was spent), so the comparison is design against design.

What the numbers say, both ways:

* **On short documents a single prompt is nearly as good.** On `ev_2027` both
  found everything; on `gold_2027` the prompt missed an item in some runs.
* **On long documents with many findings, the prompt leaves things out.** On
  `semis_2027` it missed the same four contradictions and three of four
  agreements in every run; on `copper_2027` it found 1 of 3 agreements and,
  once, invented a quote. ClashMap reads each document on its own and compares
  subject by subject, so it found more.
* **The prompt is a little more precise.** It raised no false alarms on the
  long suites; ClashMap showed one extra card on each. On the short suites
  ClashMap's latest runs had none (`gold_2027` precision 100%, 73% before the
  duplicate-card fix).
* **ClashMap is slower and costs more:** on `semis_2027` about 190k tokens and
  9 minutes, against 9k tokens and 5 seconds.
* **`semis_2027` is no longer a blind test.** Its first ClashMap run (19 / 23)
  exposed three bugs: PDF line wraps cut sentences into fragments before the
  gap pass, and two words ("after the shortages of 2021", "customers replacing
  imported chips") were read as signs a newer report had revised an older one,
  so real clashes were downgraded. The fixed run found 8 of 10 contradictions
  and every trap, agreement and single-source point (21 / 23); re-verified with
  the last fix, the mature-node clash is confirmed too. The one it still
  explains away is export controls, where the newer report writes "the policy
  environment has shifted since the start of the year ... we now expect",
  which is an update by the same rule as the NAND trap. The fixes were then
  re-run on `gold_2027` and `ev_2027`: 13 / 13 and 12 / 12, no false alarms.
* **Every ClashMap quote is checked.** A strict check (`backend/audit/quotes.py`)
  found every one of ClashMap's quotes word for word in the right source, on
  every suite (for example 135 of 135 on `copper_2027`, 213 of 213 on
  `semis_2027`).

**Check an AI answer** turns this into something a reader can do with any
assistant: paste its answer about the same documents, and ClashMap checks every
quote and figure in it against the sources, lists the verified contradictions
the answer never mentions (with their evidence), and flags apparent clashes it
mentions that the verifier explained, with the reason. No model is used.

Saved runs are in `eval_results/` and re-score without API calls with
`--from-file`. `samples/semis_2027/SCORECARD_do_not_upload.pdf` lists every
item, with a column for scoring another assistant.

## Status

- [x] **Phase 0** — schemas, config, Gemini provider, retry + self-correction, trace
- [x] **Phase 1** — labelled corpus + answer key, ingest, unit normalization
- [x] **Live API verified** — all configured models answer; embeddings separate
      same-subject claims (cos 0.97) from unrelated ones (cos 0.65)
- [x] **Phase 2** — extractor + aligner, runnable from the CLI
- [x] **Phase 3** — judge + verifier + eval: 100% precision / 100% recall,
      3 / 3 traps on live runs; daily-quota fallback, outage-tolerant pipeline
- [x] **Phase 4** — reporter (summary, ranked takeaways, matrix; verified
      findings only), FastAPI, local storage, background jobs, recorded replay
- [x] **Phase 5** — frontend: live pipeline view, verifier headline, side-by-side
      evidence with highlighted quotes, matrix, upload, recorded replay
- [x] **Phase 6** — Firestore + Cloud Storage store, container and Cloud Run deploy
      script; deployed on 12 Dec 2026 with `deploy/deploy.sh` to
      https://clashmap-684311129497.us-central1.run.app (health check: Firestore
      storage, Gemini ready; the recorded-run smoke test completed)
- [x] **Phase 7** — upload and live run tested in the browser; a merge bug it
      surfaced is fixed; demo script with fallback plan and Q&A in [DEMO.md](DEMO.md)

## Out of scope for the MVP

User accounts, learning from feedback, more than 4 documents, OCR for scanned
PDFs, multi-language.
