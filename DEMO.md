# ClashMap: demo script

A five-minute live demo, with a three-minute cut, a fallback plan and answers
to the questions judges are likely to ask. Every number here comes from a
real run or test and can be checked in the repo.

---

## The one sentence

> Ask an LLM whether three reports contradict each other and it says yes far
> too often. ClashMap separates genuine disagreements from updates and
> scenarios, and lets a second agent overrule the first.

Say this in the first 15 seconds and repeat it at the close.

---

## Before you go on stage

**The day before**

- [ ] Don't run live analyses on demo day except the two in the demo. A live
      run makes about **26 model calls**. On the free tier `gemini-3.5-flash-lite`
      allows **500 requests a day** (about 20 runs) and `gemini-3.6-flash`,
      the verifier's and reporter's stronger model, only **20 a day**. Quotas
      reset at midnight Pacific time.
- [ ] Check the API key works: `curl localhost:8000/api/health` should show
      `"api_key_configured": true`.
- [ ] If deployed, open the Cloud Run or Firebase URL from the demo laptop's
      network; a venue's Wi-Fi may block it.
- [ ] Have the three sample files on the desktop for the upload beat:
      `backend/tests/fixtures/gold_2027_{a,b,c}.md`.

**Ten minutes before**

- [ ] Start the app (`uvicorn backend.app.main:app` with the built frontend,
      or the deployed URL) and load the home page once so fonts are cached.
- [ ] Open three tabs. **Tab 1**: the home page. **Tab 2**: click
      **Run it live** now, so its result is ready when you go on stage.
      **Tab 3**: the home page again.
- [ ] Zoom the browser to 125% so the back row can read the quotes.
- [ ] Turn off notifications. Close every other tab.

---

## The five-minute script

A live run takes **1 to 7 minutes** on the free tier (longest when the
verifier gets the stronger model, which allows only a few requests a
minute). So the live result you discuss is one you **started before going on
stage**, and you start a second one on stage only to show the pipeline
working. Both live runs and the recording are labelled on screen; never pass
one off as another.

| Time | Do | Say | Criterion |
|---|---|---|---|
| **0:00** | Tab 1, home page. Let the looping specimen play. | The one sentence. "Analysts at S&P read several reports on one topic and need to know where they actually disagree." | — |
| **0:20** | Tab 3: click **Run it live**. Switch back to Tab 1. | "That's a live run starting on Gemini. On the free tier it takes a few minutes, so I started another one before we began. First, a recorded run." | MVP completeness |
| **0:30** | Tab 1: click **Watch the recorded run**. Point at the **replay** badge. | "This is a real run, recorded and replayed. Three advisor reports on the 2027 gold outlook." | — |
| **0:40** | Point at the pipeline as stations light up. | "Six stages: ingest, then five agents: extract, align, judge, verify, report. The aligner uses Gemini embeddings so only 44 of the 496 possible claim pairs go any further." | Agentic behaviour, Google tech |
| **1:10** | The clash map: arcs march while **checking**. | "Each arc is a candidate contradiction between two sources, oldest source on the left. Right now the judge has flagged six." | Innovation |
| **1:25** | Arcs settle: four solid red, two dotted steel; the figures across the top count up. | "Then a second agent, the verifier, re-reads the full paragraphs and tries to reject each one. Four stand. Two it explains away." | **Verifier** |
| **1:45** | Click **Explained** in the sidebar; pick the end-2026 fed funds card (TEMPORAL). | "4.25% against 3.75%: a naive model calls that a contradiction. But the newer report says, in the very next sentence, that it replaces its January figure. That's an update, not a disagreement." | **Taxonomy** |
| **2:15** | In the same list, pick the dollar-scenario card (CONDITIONAL). | "$3,800 against $2,600, a $1,200 gap. But they're two scenarios under opposite dollar paths. Both can be true." | **Taxonomy** |
| **2:35** | Back to **Overview**; click a takeaway's **Evidence:** link. It opens the 2027 average price card in **Contradictions**. | "Every finding is evidence-first: the exact sentence from each source, paragraph and character offsets, side by side. A quote we can't find in the source is treated as a hallucination and dropped." | **Evidence view** |
| **3:05** | Switch to Tab 2, the live run you started before going on stage. Glance at Tab 3 to show it still working. | "And here's a live one." Read its headline. If it differs from the recording, say so: "Live runs vary a little; the verifier is what keeps that variance from becoming false alarms." | Agentic behaviour |
| **3:30** | Click **Agents & trace**: the stages' small print (calls, self-corrections, **settled in Python**, fallback model) and the trace table. | "Numbers are compared in Python, not by the model: 1,180 tonnes and 1.18 kt are the same, 3,650 and 3,350 tonnes are not. When the stronger model's quota runs out, the run falls back to Flash-Lite and says so." | Technical depth |
| **3:55** | Show the architecture (README diagram, or one slide). | "It runs on Cloud Run and calls Gemini through Vertex AI, signed in as its service account, so there is no API key to leak. Firestore holds results, Cloud Storage holds uploads and oversized results, and Firebase Hosting sits in front." | GCP, scalability |
| **4:20** | One slide or the README's results table. | "We wrote the answer key before any agent existed: 4 real contradictions, 3 traps. In our latest live run the verifier lifted precision from 80% to 100% at 100% recall, removed the only false alarm and caught 3 of 3 traps." | Credibility |
| **4:45** | Back to **Overview** and the clash map. | Repeat the one sentence. "That's ClashMap." | — |

### The three-minute cut

Keep 0:00–0:30 (recorded run only; skip the live tab), 1:10–2:15 (clash map,
verifier, one explained card), 2:35–3:05 (evidence), and close with the
results line. Drop the live run, the pipeline small print and the
architecture.

---

## If something goes wrong

| Problem | What you see | Do this |
|---|---|---|
| Live run is slow | A stage shows a **quota wait** | Expected on the free tier, and the UI says so. Show the Tab 2 result you started before going on stage; leave Tab 3 running. |
| Live run is degraded | Highlighted warnings at the top: "could not be judged" or "shown as unverified" | Point at them: "Free-tier quota ran out mid-run. Nothing fails silently: it tells you exactly which parts are missing." Then go back to the recorded run. |
| Live run fails | Status **FAILED** | "That's the free tier." Stay on the recorded run; it carries the whole demo. |
| No network | Home page doesn't load from the deployed URL | Run locally. Replay needs no network and no API key: `mode=replay` reads `backend/demo/recordings/gold_2027.json`. |
| Upload asked for | — | Drag the three fixture files anywhere onto the start page (or press **Upload your documents**), then **Analyse 3 reports** in the panel. With one file the panel says "Add at least one more report" and Analyse stays off. |

**Never** describe the replay as live. It is labelled `replay` in the UI and
the API (`mode: "replay"`, `replay_of: <id>`).

---

## Judge Q&A

**"Isn't this just a prompt?"**
No. Six agents with typed inputs and outputs, and three things a prompt can't
do: the verifier can overrule the judge; numbers and units are compared in
Python (`backend/ingest/normalize.py`); and every quote is checked against the
source text, and dropped if it isn't there. The trace table at the bottom of
each analysis shows every stage's model, calls, retries and tokens.

**"Why not just paste the documents into ChatGPT?"**
On short documents, you can: we measured it. A one-prompt baseline on the
same model scored as well as ClashMap on our short sets. On long documents
with many findings it leaves things out: on our semiconductor stress test it
found 14 of 23 planted items, the same misses every run, and ClashMap found
21 (19 before tonight's fixes; we say so, because that set is no longer
blind). The prompt was a little more precise (ClashMap showed one duplicate
card) and far cheaper. The other differences: every ClashMap quote
is checked against the source in code, the output is structured and typed,
and the result is measured against answer keys rather than trusted. And you
can check ChatGPT's answer inside ClashMap: *Check an AI answer*.

**"What is Check an AI answer?"**
Paste another assistant's answer about the same documents. Every quote and
figure in it is looked up in the source the answer credits (table columns
and names on the line count), with no model involved. Each gets: in the
source, wrong source, reworded (with the real sentence), or not in the
sources. On the EV sample, ChatGPT's 21 quotes all checked out, and the view
says so. The example button plants three mistakes to show every verdict.

It also answers the other question: **what did that answer leave out?**
"Did it find every contradiction?" lists each contradiction ClashMap verified
that the answer never mentions, with the quotes from both sources, and each
apparent clash the answer mentions that ClashMap explained, with the reason.
On the gold sample, a typical answer calls the 3.75% vs 4.25% fed funds rate a
contradiction; ClashMap shows Meridian revised its own projection after the
March cut.

**Live version of this, if a judge asks "why not GPT?":** give the judge's
own ChatGPT the 3 semis PDFs (not the scorecard), paste its answer into
*Check an AI answer*, and read the three panels together: what it missed,
what it called a clash that isn't, and whether its quotes are real. Whatever
ChatGPT gets right, ClashMap shows it; whatever it gets wrong, ClashMap
catches it. Never promise that ChatGPT will fail: it may score well.

**"How do you know it works?"**
A labelled corpus with an answer key written before the agents
(`backend/tests/fixtures/answer_key.json`) and an eval harness
(`python -m backend.eval.run`). It scores precision and recall before and
after the verifier, so the verifier's own contribution is measured.
Four labelled suites in all, and 367 backend tests and 29 frontend tests run offline.

**"What does the verifier actually add?"**
On our latest clean live run: precision 80% before, 100% after, with
recall unchanged at 100%; it removed the run's one false alarm. The two runs
before that moved from 73–80% to 100%. It is prompted to look for reasons to reject and sees the
full surrounding paragraphs, not just the extracted claim.

**"Did anything break during testing?"**
Yes, and we fixed it. In one live run the aligner put a genuine 2027 Fed
clash and the end-2026 rate trap in one group, and our de-duplication merged
them, so the verifier ruled on the pair as one timing case and lost the real
clash. Merges now also require the same time period, with a regression test,
and the next clean live run confirmed all 4 real contradictions.

**"Why Gemini? Which models?"**
Flash-Lite for the high-volume stages (extract, align, judge), Flash for the
two stages where judgement matters most (verify, report), and
`gemini-embedding-2` to group claims. In the recorded run, the aligner's
embeddings cut 496 possible claim pairs to 44 before any model compares them. On the free
tier, Flash allows 20 requests a day, so the app falls back to Flash-Lite
and records that in the trace.

**"The brief suggested Google ADK. Why didn't you use it?"**
It runs on ADK too. `adk web backend/adk` loads ClashMap as an ADK
`SequentialAgent` of six agents, one per stage, passing the analysis through
ADK session state ([`backend/adk/agents.py`](backend/adk/agents.py)). Each
ADK agent runs the same stage code the web service runs, so the two cannot
drift, and a test checks that both give the same findings. The service keeps
its own small orchestrator because the hard parts needed full control:
per-model rate limits, retries, falling back when a daily quota runs out, a
trace of every call, and live progress written to Firestore after each stage.

**"How does it scale?"**
Analyses go through a Cloud Tasks queue. The API only saves the upload and
enqueues a task; Cloud Tasks calls the service back with a signed token, and
the analysis runs on whichever Cloud Run instance gets it. The queue caps how
many analyses run at once (two, to fit the Gemini quota), while Cloud Run
scales out for everything else. All state is in Firestore and Cloud Storage,
so any instance can answer a poll. Runs that die mid-way are detected with a 15-minute
heartbeat lease and marked failed rather than left "running" forever. Within
a run, stages fan out per document and per group on a thread pool.

**"What about more than four documents, or scanned PDFs?"**
Out of scope for the MVP. The limit of four keeps every run inside the free
tier; the embedding pre-filter is what would let it grow. Scanned PDFs need
OCR (Document AI would be the Google choice).

**"What would you build next?"**
Analyst feedback on rulings (agree or disagree with the verifier) feeding the
eval set; a queue-backed job runner; alerts when a newly uploaded report
contradicts one already on file.

**"Is the data safe?"**
The Cloud Run service runs as its own service account with only the roles
it needs, the bucket blocks public access, and the API key lives in Secret
Manager. No user accounts in the MVP; that's the first thing to add before
real client documents.

## The LinkedIn teaser

`docs/clashmap-teaser.mp4` (1080 x 1080) and `docs/clashmap-teaser-4x5.mp4`
(1080 x 1350, fills more of the mobile feed): 30 s, with a voiceover and large
captions, because LinkedIn plays video muted until it is tapped. Words in
[`scripts/demo/teaser.json`](scripts/demo/teaser.json); recorded by
[`scripts/record-teaser.cjs`](scripts/record-teaser.cjs), which takes each frame
straight from Chrome at twice the size and scales it down, so small text stays
sharp. The voice uses the full-precision Kokoro model (`kokoro-v1.0.onnx`):

```bash
python scripts/demo/narrate.py kokoro-v1.0.onnx voices-v1.0.bin tclips/ scripts/demo/teaser.json
```

```bash
ANALYSIS_ID=<a completed gold replay> node scripts/record-teaser.cjs tout/ tclips/timing.json
```

```bash
python scripts/demo/mix.py tout/ tclips/ docs/clashmap-teaser.mp4 1080x1080
```

For the 4:5 cut, record with `SIZE=1080x1350` and mix with `1080x1350`:

```bash
SIZE=1080x1350 ANALYSIS_ID=<a completed gold replay> node scripts/record-teaser.cjs tout45/ tclips/timing.json
```

```bash
python scripts/demo/mix.py tout45/ tclips/ docs/clashmap-teaser-4x5.mp4 1080x1350
```

## The demo video

`docs/clashmap-demo.mp4`: 2 min 54 s, 1080p, with a voiceover and captions. It runs problem, gap, product, proof: the problem analysts face, what one prompt to a chatbot misses (measured), the product, then the measured results and the live deployment.
The app part is the gold sample's real recorded run, replayed, then **Check an AI
answer** on a sample chatbot answer we wrote with three planted mistakes
([`scripts/demo/chatbot_answer.txt`](scripts/demo/chatbot_answer.txt)). The
result cards are the measured ClashMap vs one-prompt numbers. No Gemini call is
needed to record it.

The voice is Kokoro-82M (Apache-2.0), an open text-to-speech model run
offline, voice `af_heart`. The words are in
[`scripts/demo/narration.json`](scripts/demo/narration.json). The video is paced
by the voice: every scene is held as long as its narration.

To remake it, for example against the deployed site or with another voice
(`am_michael` is a male voice):

```bash
pip install kokoro-onnx soundfile
python scripts/demo/narrate.py kokoro-v1.0.int8.onnx voices-v1.0.bin clips/
```

```bash
APP_URL=https://<your-project>.web.app/ SITE_LABEL=<your-project>.web.app node scripts/record-demo.cjs out/ clips/timing.json
```

```bash
python scripts/demo/mix.py out/ clips/ docs/clashmap-demo.mp4
```

Locally, run the backend with `REPLAY_SECONDS=19` so the replay ends with its
narration.

To use your own voice instead: record one WAV per scene, named by the scene ids
in `narration.json` (`clips/title.wav`, `clips/problem.wav`, ...), write
`clips/timing.json` with each clip's length in seconds, and run the last two
commands.
