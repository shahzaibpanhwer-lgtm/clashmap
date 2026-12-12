# Deploy ClashMap to Google Cloud (about 15 minutes)

This puts ClashMap on a public URL: Cloud Run (web app and API), Gemini on
Vertex AI, Cloud Tasks (the analysis queue), Firestore and Cloud Storage, with
Firebase Hosting in front. Everything runs from **Google Cloud Shell**, a
terminal in the browser with `gcloud` already installed, so nothing needs
installing on your own computer (Windows included).

## What is deployed now

ClashMap runs on **Google Cloud Run** in `us-central1` (project
`gdp-event-mkxcax`): https://clashmap-684311129497.us-central1.run.app. It was
deployed on 12 December 2026 with:

```bash
PROJECT=gdp-event-mkxcax GEMINI_BACKEND=api_key JOB_QUEUE=thread ./deploy/deploy.sh
```

That deployment uses a Gemini API key from Google AI Studio, kept in Secret
Manager, an in-process job queue, Firestore and Cloud Storage. Screenshot and
details: [docs/evidence/cloud-run/](docs/evidence/cloud-run/README.md).

## Before you start

- A Google account.
- A Google Cloud project with **billing linked**. Cloud Run needs it. A
  hackathon demo stays inside the free monthly allowances of Cloud Run,
  Firestore, Cloud Storage and Cloud Tasks; Gemini calls on Vertex AI are billed
  per token (an analysis is a few cents or less).
- Set a **budget alert** first: Console → Billing → Budgets & alerts → Create
  budget, for example $5 with alerts at 50% and 100%.

## 1. Open Cloud Shell

Go to https://console.cloud.google.com, pick your project at the top, and click
the **Activate Cloud Shell** button (`>_`) in the top-right corner.

## 2. Get the code

```bash
git clone https://github.com/shahzaibpanhwer-lgtm/clashmap.git
```

```bash
cd clashmap
```

If the repository is private, GitHub asks for a username and a personal access
token (GitHub → Settings → Developer settings → Personal access tokens), not
your password. Use the branch your latest work is on, for example:

```bash
git checkout main
```

## 3. Deploy

Replace `your-project-id` with your project's ID (shown on the console home
page; it is not the project name):

```bash
PROJECT=your-project-id ./deploy/deploy.sh --hosting
```

The script is safe to run again. It enables the APIs, creates the Firestore
database, a private bucket, the Cloud Tasks queue and a least-privilege service
account, builds the container with Cloud Build, deploys it to Cloud Run, and
then **replays the recorded sample through the queue** as a smoke test. The
first run takes about 10 minutes, most of it the container build.

`--hosting` also deploys the web app to Firebase Hosting. The first time, run
this once before the deploy and follow the link it prints:

```bash
npx firebase-tools login --no-localhost
```

If Firebase is not yet enabled on the project, open
https://console.firebase.google.com, choose **Add project**, and pick your
existing Google Cloud project.

## 4. Check it

The script prints two URLs:

- `https://<service>-<hash>.<region>.run.app`: Cloud Run.
- `https://<project-id>.web.app`: Firebase Hosting (with `--hosting`).

Open either one, press **Watch the recorded run**, then upload the three files
in `samples/ev_2027/` to run a live analysis. The last lines of the script say
`Replay …: COMPLETE (cloudtasks)` when the queue works end to end.

## Options

Set these in front of the command, like `PROJECT`:

| Variable | Default | Meaning |
|---|---|---|
| `REGION` | `us-central1` | Where everything runs. `asia-south1` is closer to Pakistan. |
| `GEMINI_BACKEND` | `vertex` | `api_key` uses an AI Studio key from Secret Manager instead; the script asks for it once, hidden. |
| `JOB_QUEUE` | `cloudtasks` | `thread` runs analyses in-process on a single instance. |
| `QUEUE_CONCURRENCY` | `2` | Analyses running at once, across all instances. |
| `MAX_INSTANCES` | `4` | Cloud Run instances for page loads, polls and questions. |

## If something goes wrong

- **`Billing account not configured`**: link billing to the project (Console →
  Billing), then run the script again.
- **A Vertex AI error naming a model** (`404 … Publisher Model … not found`):
  the model IDs in `.env.example` are the Gemini API's. Check which ones Vertex
  AI serves in your region (Console → Vertex AI → Model Garden), then redeploy
  with them, for example
  `EXTRACTOR_MODEL=… VERIFIER_MODEL=… PROJECT=… ./deploy/deploy.sh`.
  Or use `GEMINI_BACKEND=api_key`, which uses the same models as local runs.
- **The smoke test stays `PENDING`**: open Console → Cloud Tasks →
  `clashmap-analyses` and look at the task's last attempt. Redeploying with
  `JOB_QUEUE=thread` gives a working single-instance setup meanwhile.
- **Logs**: Console → Cloud Run → `clashmap` → Logs. Every agent call is logged
  with its stage.

To remove everything afterwards, delete the project (Console → IAM & Admin →
Settings → Shut down), which stops all billing for it.
