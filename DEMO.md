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

**"How do you know it works?"**
A labelled corpus with an answer key written before the agents
(`backend/tests/fixtures/answer_key.json`) and an eval harness
(`python -m backend.eval.run`). It scores precision and recall before and
after the verifier, so the verifier's own contribution is measured.
About 280 backend tests and 16 frontend tests run offline.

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

## The demo video and its voiceover

`docs/clashmap-demo.mp4` (about 2 minutes, 1080p, captions burned in, no sound) is
recorded by `scripts/record-demo.cjs`. The app part is the gold sample's real
recorded run, replayed, and one live "Ask the sources" answer. Re-record it
against the deployed site with `APP_URL=https://<your-project>.web.app/` and
`SITE_LABEL=<your-project>.web.app` so the last card shows the real address.

Read this over the video (about 130 words a minute, slow and clear):

| Time | Say |
|---|---|
| 0:00 | This is ClashMap. You give it the reports, and it shows you exactly where they disagree. |
| 0:06 | Here are three outlooks on gold for 2027: thirty-eight hundred, twenty-six hundred and thirty-one hundred dollars. Some of those gaps are real disagreements. Some are not. Today an analyst reads all three to find out which. |
| 0:13 | You upload two to four documents. We'll watch a real recorded run on the gold sample. |
| 0:21 | Six agents work in order. Ingest splits the documents. The extractor pulls out claims with exact quotes. The aligner uses Gemini embeddings to pair up claims about the same thing. The judge flags possible clashes, and the verifier re-checks every one on a stronger model. |
| 0:38 | Every Gemini call, token and second is traced. |
| 0:43 | The result: four genuine contradictions, two differences that are explained, and four points of agreement. |
| 0:50 | Every contradiction opens to its evidence: the two quotes side by side, highlighted in the source, with the paragraph they came from. |
| 1:03 | The judge flagged six clashes. The verifier overruled two. One is a newer forecast replacing an older one; the other is a different scenario. They are shown as explained, with the reason, not as contradictions. |
| 1:14 | You can also ask the sources a question. This answer is live from Gemini, and every quote in it is checked against the documents in code before you see it. |
| 1:38 | The report exports to Markdown or PDF. |
| 1:42 | On our labelled test set, the verifier took precision from eighty to one hundred percent, with every real contradiction found. |
| 1:50 | It runs on Google Cloud: Cloud Run, Gemini on Vertex AI, Cloud Tasks, Firestore and Firebase Hosting, and the agents also run on the Agent Development Kit. |
| 1:57 | ClashMap. Don't read three reports. Read where they disagree. |

To add the narration: record it as `voice.m4a`, then

```bash
ffmpeg -i docs/clashmap-demo.mp4 -i voice.m4a -c:v copy -c:a aac -shortest clashmap-demo-voice.mp4
```
