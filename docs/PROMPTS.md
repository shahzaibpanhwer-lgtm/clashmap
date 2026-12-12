# Prompt and audit log

This file lists every prompt ClashMap sends to Gemini and where it lives in the code. It also shows how each prompt changed, and where the record of each run is kept. Everything here comes from the repository and its git history.

## 1. The prompts

Each agent reads its prompt from a versioned Markdown file in [`backend/agents/prompts/`](../backend/agents/prompts/). They are loaded by `load_prompt()` and `render_prompt()` in [`backend/agents/base.py`](../backend/agents/base.py). Prompts are kept as files, not strings in code, so they can be tuned and compared with `git diff`.

`render_prompt()` fills `{{placeholders}}` itself instead of using `str.format`, because every prompt contains JSON examples. It refuses to send a prompt that still has an unfilled placeholder.

### Prompts in use

| Agent / feature | Prompt file | Words | What it asks the model | Called from |
|---|---|---|---|---|
| Extractor | [`extractor.v1.md`](../backend/agents/prompts/extractor.v1.md) | 884 | Pull each checkable claim out of a document, with its subject, value, conditions and an exact quote | `backend/agents/extractor.py` |
| Extractor, second pass | [`extractor_gap.v2.md`](../backend/agents/prompts/extractor_gap.v2.md) | 311 | Read again, sentence by sentence, for claims the first pass missed | `backend/agents/extractor.py` |
| Aligner | [`aligner.v1.md`](../backend/agents/prompts/aligner.v1.md) | 449 | Group claims from different sources that talk about the same thing | `backend/agents/aligner.py` |
| Judge | [`judge.v1.md`](../backend/agents/prompts/judge.v1.md) | 411 | For one group: contradiction (DIRECT, NUMERIC, TEMPORAL, CONDITIONAL), consensus, or unique | `backend/agents/judge.py` |
| Verifier | [`verifier.v3.md`](../backend/agents/prompts/verifier.v3.md) | 633 | Answer fixed checks on each contradiction (same subject? same period? same conditions?). Code makes the final decision | `backend/agents/verifier.py` |
| Reporter | [`reporter.v1.md`](../backend/agents/prompts/reporter.v1.md) | 356 | Write the summary from verified findings only | `backend/agents/reporter.py` |
| Ask the sources | [`ask.v1.md`](../backend/agents/prompts/ask.v1.md) | 254 | Answer a question from the uploaded excerpts only, with quotes that are then checked | `backend/agents/ask.py` |
| One-prompt baseline (eval only) | [`baseline.v1.md`](../backend/agents/prompts/baseline.v1.md) | 414 | The single "find the contradictions" prompt ClashMap is measured against | [`backend/eval/baseline.py`](../backend/eval/baseline.py) |

### Version history

Older versions stay in the folder so each change can be diffed.

| Prompt | Version | First commit | Date | Why it changed |
|---|---|---|---|---|
| extractor | v1 | `8e3318e` | 10 Dec | First version, tuned on live runs ("extractor and aligner agents, tuned live") |
| extractor_gap | v1 | `8e3318e` | 10 Dec | First second-pass prompt |
| extractor_gap | **v2** | `181bbac` | 11 Dec | "Sentence-level gap pass": reads each sentence, so claims buried in long paragraphs are not missed |
| aligner | v1 | `8e3318e` | 10 Dec | First version |
| judge | v1 | `4c76065` | 10 Dec | First version |
| verifier | v1 | `4c76065` | 10 Dec | First version: the model gave the verdict itself |
| verifier | v2 | `9fbb6b9` | 10 Dec | "Verifier answers checks; code applies the decision order". The model only answers yes/no checks, and Python decides, so the rule is the same on every run |
| verifier | **v3** | `16d1263` | 11 Dec | "Let the verifier take a second, wider look when it is unsure". When unsure, it reads more of the source before deciding |
| reporter | v1 | `128e867` | 10 Dec | First version (small edit in `cab21fa`, same day) |
| ask | v1 | `c24b546` | 11 Dec | "Ask the sources: grounded answers with checked quotes" |
| baseline | v1 | `f528cb8` | 11 Dec | "Check an AI answer, and a one-prompt baseline for the eval" |

To see exactly what changed between two versions:

```bash
git diff --no-index backend/agents/prompts/verifier.v2.md backend/agents/prompts/verifier.v3.md
```

## 2. The audit trail of each run

Every analysis keeps a trace with one row per agent. The trace is built in [`backend/pipeline/trace.py`](../backend/pipeline/trace.py) and saved with the result: in Firestore on Cloud Run, or in `.data/` locally. Each row records:

| Field | Meaning |
|---|---|
| `agent`, `step_index` | Which of the six agents, in order |
| `status`, `error` | Whether it finished, and the error if not |
| `model` | The Gemini model that agent used |
| `llm_calls`, `retries` | How many model calls it made and how many were retried |
| `prompt_tokens`, `output_tokens` | Tokens sent and received |
| `inputs_count`, `outputs_count` | For example, claims in and groups out |
| `started_at`, `finished_at`, `duration_ms` | Timing |
| `message`, `detail` | What the agent did, in plain words, plus counters |

In the app, open any analysis and choose **Agents & trace** to see this table. The recorded demo run, [`backend/demo/recordings/gold_2027.json`](../backend/demo/recordings/gold_2027.json), includes its full trace.

The prompt text itself is not stored per run: it is fixed by the versioned file named above, so the code version identifies the prompt exactly.

Each finding also carries its own audit fields from the verifier: `verifier_status`, `verifier_reason` and `verifier_trail` (the checks it answered).

## 3. Checks done in code, without a model

These parts give the same answer on every run, because no model is involved:

- [`backend/audit/quotes.py`](../backend/audit/quotes.py): a quote passes only if its words appear in the source in that order. Only case, spacing and curly quotes or dashes are ignored.
- [`backend/audit/answer.py`](../backend/audit/answer.py): **Check an AI answer**. Paste another assistant's answer, and each quote and figure is marked verbatim, wrong source, reworded (with the real sentence shown) or not found.
- [`backend/audit/coverage.py`](../backend/audit/coverage.py): which of ClashMap's verified findings the pasted answer mentions, and which it left out.

## 4. Evaluation logs

| What | Where |
|---|---|
| Console logs of each eval run (pipeline and baseline, four test sets) | [`eval_results/log_*.txt`](../eval_results/) |
| Logs and runs from before the merge fix, kept so the change can be checked | [`eval_results/pre_merge_fix/`](../eval_results/pre_merge_fix/) |
| Every saved run, as full JSON (12 baseline runs, 5 pipeline runs) | [`eval_results/runs/`](../eval_results/runs/) |
| Answer keys, one per test set (each committed once and never edited since: check with `git log` on the file) | [`backend/tests/fixtures/answer_key.json`](../backend/tests/fixtures/answer_key.json) (gold), [`copper_2027`](../backend/tests/fixtures/copper_2027/answer_key.json), [`ev_2027`](../samples/ev_2027/answer_key.json), [`semis_2027`](../samples/semis_2027/answer_key.json) |

To re-score the saved runs without any API calls:

```bash
python -m backend.eval.run --from-file eval_results/runs/pipeline_gold_2027_*.json
```

## 5. AI tools used to build ClashMap

From the git history:

- 70 commits carry a `Co-Authored-By: Claude` trailer: code written with Claude Code, then reviewed and merged by the team through pull requests.
- 1 commit (`38b76d6`, live Gemini setup and diagnostics) carries a `Co-authored-by: Copilot` trailer.
- The UI was designed in [Google Stitch](https://stitch.google.com/projects/9990112356936843441). The Gemini API key comes from Google AI Studio ([screenshot](evidence/ai-studio-api-key.png)).

The team's own chat prompts to these tools are not copied here.
