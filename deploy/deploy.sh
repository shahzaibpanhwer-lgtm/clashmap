#!/usr/bin/env bash
# Deploy ClashMap to Google Cloud: Cloud Run (web app + API), Vertex AI
# (Gemini), Firestore (results), Cloud Storage (uploads), and optionally
# Firebase Hosting in front.
#
#   PROJECT=my-project ./deploy/deploy.sh              # Cloud Run only
#   PROJECT=my-project ./deploy/deploy.sh --hosting    # + Firebase Hosting
#
# Gemini runs on Vertex AI by default: the service account signs in, so there
# is no API key to store or leak. GEMINI_BACKEND=api_key uses an AI Studio key
# kept in Secret Manager instead.
#
# Analyses go through a Cloud Tasks queue by default (JOB_QUEUE=cloudtasks), so
# Cloud Run can run several instances while the queue caps how many analyses
# share the Gemini quota at once. JOB_QUEUE=thread runs them in-process on a
# single instance instead.
#
# Safe to run again: each setup step is skipped when it is already done.
# Needs: gcloud (logged in: `gcloud auth login`), a project with billing linked.
# --hosting also needs Node and a Firebase login (`npx firebase-tools login`).

set -euo pipefail

PROJECT="${PROJECT:?set PROJECT to your Google Cloud project id}"
# us-central1 keeps Cloud Storage inside its free tier; pick a closer region
# (e.g. asia-south1) for lower latency if that matters more.
REGION="${REGION:-us-central1}"
SERVICE="${SERVICE:-clashmap}"
BUCKET="${BUCKET:-${PROJECT}-clashmap}"
SECRET="${SECRET:-gemini-api-key}"
GEMINI_BACKEND="${GEMINI_BACKEND:-vertex}"
VERTEX_LOCATION="${VERTEX_LOCATION:-global}"
# Pacing for a billed project. The app's defaults are free-tier quotas, which
# would make a paid run needlessly slow.
MODEL_RPM="${MODEL_RPM:-gemini-3.5-flash-lite:60,gemini-3.6-flash:30,gemini-embedding-2:300}"
JOB_QUEUE="${JOB_QUEUE:-cloudtasks}"
TASKS_QUEUE="${TASKS_QUEUE:-clashmap-analyses}"
# Analyses running at once, across all instances.
QUEUE_CONCURRENCY="${QUEUE_CONCURRENCY:-2}"
MAX_INSTANCES="${MAX_INSTANCES:-4}"
[[ "$JOB_QUEUE" == cloudtasks || "$JOB_QUEUE" == thread ]] ||
  { echo "JOB_QUEUE must be cloudtasks or thread" >&2; exit 1; }
[[ "$GEMINI_BACKEND" == vertex || "$GEMINI_BACKEND" == api_key ]] ||
  { echo "GEMINI_BACKEND must be vertex or api_key" >&2; exit 1; }
SA_NAME="${SA_NAME:-clashmap-run}"
SA="${SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
HOSTING=false
[[ "${1:-}" == "--hosting" ]] && HOSTING=true

cd "$(dirname "$0")/.."
step() { printf '\n== %s\n' "$*"; }

step "Project ${PROJECT}, region ${REGION}"
gcloud config set project "$PROJECT" >/dev/null

step "Enable APIs"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com firestore.googleapis.com \
  secretmanager.googleapis.com storage.googleapis.com
if [[ "$GEMINI_BACKEND" == vertex ]]; then gcloud services enable aiplatform.googleapis.com; fi
if [[ "$JOB_QUEUE" == cloudtasks ]]; then gcloud services enable cloudtasks.googleapis.com; fi

step "Firestore database (Native mode)"
if ! gcloud firestore databases describe --database="(default)" >/dev/null 2>&1; then
  gcloud firestore databases create --database="(default)" --location="$REGION" \
    --type=firestore-native
fi

step "Cloud Storage bucket gs://${BUCKET} (private)"
if ! gcloud storage buckets describe "gs://${BUCKET}" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://${BUCKET}" --location="$REGION" \
    --uniform-bucket-level-access --public-access-prevention
fi

if [[ "$GEMINI_BACKEND" == api_key ]] && ! gcloud secrets describe "$SECRET" >/dev/null 2>&1; then
  step "Gemini API key in Secret Manager (${SECRET})"
  # Read without echo; the key never lands in shell history or a file.
  read -rsp "Paste your Gemini API key (hidden): " GEMINI_KEY; echo
  [[ -n "$GEMINI_KEY" ]] || { echo "No key given." >&2; exit 1; }
  printf '%s' "$GEMINI_KEY" | gcloud secrets create "$SECRET" \
    --replication-policy=automatic --data-file=-
  unset GEMINI_KEY
fi

step "Service account ${SA} (least privilege)"
if ! gcloud iam service-accounts describe "$SA" >/dev/null 2>&1; then
  gcloud iam service-accounts create "$SA_NAME" --display-name="ClashMap on Cloud Run"
fi
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:${SA}" \
  --role=roles/datastore.user --condition=None >/dev/null
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
  --member="serviceAccount:${SA}" --role=roles/storage.objectAdmin >/dev/null
if [[ "$GEMINI_BACKEND" == vertex ]]; then
  # Call Gemini on Vertex AI, nothing more.
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:${SA}" \
    --role=roles/aiplatform.user --condition=None >/dev/null
  LLM_FLAGS=(--clear-secrets)  # drop a key left by an earlier api_key deploy
else
  gcloud secrets add-iam-policy-binding "$SECRET" --member="serviceAccount:${SA}" \
    --role=roles/secretmanager.secretAccessor >/dev/null
  LLM_FLAGS=(--set-secrets "GEMINI_API_KEY=${SECRET}:latest")
fi

if [[ "$JOB_QUEUE" == cloudtasks ]]; then
  step "Cloud Tasks queue ${TASKS_QUEUE} (${QUEUE_CONCURRENCY} analyses at once)"
  if ! gcloud tasks queues describe "$TASKS_QUEUE" --location "$REGION" >/dev/null 2>&1; then
    gcloud tasks queues create "$TASKS_QUEUE" --location "$REGION" \
      --max-concurrent-dispatches "$QUEUE_CONCURRENCY" --max-attempts 2 --min-backoff 30s
  else
    gcloud tasks queues update "$TASKS_QUEUE" --location "$REGION" \
      --max-concurrent-dispatches "$QUEUE_CONCURRENCY" --max-attempts 2 --min-backoff 30s >/dev/null
  fi
  # The service enqueues tasks signed as itself, so it may act as itself.
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:${SA}" \
    --role=roles/cloudtasks.enqueuer --condition=None >/dev/null
  gcloud iam service-accounts add-iam-policy-binding "$SA" \
    --member="serviceAccount:${SA}" --role=roles/iam.serviceAccountUser >/dev/null
  NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
  gcloud iam service-accounts add-iam-policy-binding "$SA" \
    --member="serviceAccount:service-${NUMBER}@gcp-sa-cloudtasks.iam.gserviceaccount.com" \
    --role=roles/iam.serviceAccountTokenCreator >/dev/null
  SCALE_FLAGS=(--max-instances "$MAX_INSTANCES")
else
  # In-process jobs: extra instances would only share the same Gemini quota.
  SCALE_FLAGS=(--max-instances 1)
fi

# Model choices given on the command line (EXTRACTOR_MODEL=... ./deploy.sh)
# are passed on; otherwise the app's defaults apply.
MODEL_VARS=""
for name in EXTRACTOR_MODEL ALIGNER_MODEL JUDGE_MODEL VERIFIER_MODEL REPORTER_MODEL \
            EMBEDDING_MODEL ASK_MODEL MODEL_FALLBACKS; do
  if [[ -n "${!name:-}" ]]; then MODEL_VARS+="@${name}=${!name}"; fi
done

step "Build and deploy to Cloud Run (Cloud Build builds the Dockerfile)"
# --no-cpu-throttling: with JOB_QUEUE=thread an analysis runs in a background
# thread after the POST has returned; without it Cloud Run would freeze the
# CPU between requests. --timeout 1800: with the queue, an analysis runs inside
# the task's request, and Cloud Tasks allows a task up to 30 minutes.
gcloud run deploy "$SERVICE" --source . --region "$REGION" \
  --service-account "$SA" --allow-unauthenticated \
  --no-cpu-throttling --cpu 1 --memory 1Gi --timeout 1800 \
  --min-instances 0 "${SCALE_FLAGS[@]}" \
  --set-env-vars "^@^STORAGE_BACKEND=firestore@GCP_PROJECT_ID=${PROJECT}@GCS_BUCKET=${BUCKET}@GEMINI_BACKEND=${GEMINI_BACKEND}@VERTEX_LOCATION=${VERTEX_LOCATION}@MODEL_RPM=${MODEL_RPM}${MODEL_VARS}" \
  "${LLM_FLAGS[@]}"

URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')"

if [[ "$JOB_QUEUE" == cloudtasks ]]; then
  step "Point the queue at ${URL}"
  # Set after the first deploy, because the URL exists only then.
  gcloud run services update "$SERVICE" --region "$REGION" \
    --update-env-vars "JOB_QUEUE=cloudtasks,SERVICE_URL=${URL},TASKS_SERVICE_ACCOUNT=${SA},CLOUD_TASKS_QUEUE=${TASKS_QUEUE},CLOUD_TASKS_LOCATION=${REGION}" >/dev/null
else
  gcloud run services update "$SERVICE" --region "$REGION" \
    --update-env-vars "JOB_QUEUE=thread" >/dev/null
fi

step "Cloud Run is serving ${URL}"
curl -fsS "${URL}/api/health" && echo

step "Smoke test: replay the recorded sample end to end (no Gemini calls)"
AID="$(curl -fsS -X POST "${URL}/api/analyses/sample/gold_2027?mode=replay" | python3 -c 'import json,sys; print(json.load(sys.stdin)["analysis_id"])')"
STATUS=PENDING
for _ in $(seq 1 40); do
  sleep 3
  STATUS="$(curl -fsS "${URL}/api/analyses/${AID}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])')"
  [[ "$STATUS" == COMPLETE || "$STATUS" == FAILED ]] && break
done
if [[ "$STATUS" == COMPLETE ]]; then
  echo "Replay ${AID}: COMPLETE (${JOB_QUEUE})"
else
  echo "Replay ${AID}: ${STATUS}. If it stays PENDING with JOB_QUEUE=cloudtasks, check the" >&2
  echo "queue in the console, or redeploy with JOB_QUEUE=thread." >&2
fi

if $HOSTING; then
  step "Firebase Hosting (web app on the CDN, /api/** rewritten to Cloud Run)"
  sed -e "s/\"serviceId\": \"clashmap\"/\"serviceId\": \"${SERVICE}\"/" \
      -e "s/\"region\": \"us-central1\"/\"region\": \"${REGION}\"/" firebase.json > .firebase.deploy.json
  (cd frontend && npm ci --no-audit --no-fund && npm run build)
  # The config stays at the repo root: "public" is resolved relative to it.
  npx --yes firebase-tools deploy --only hosting --project "$PROJECT" --config .firebase.deploy.json
  rm -f .firebase.deploy.json
  step "Firebase Hosting is serving https://${PROJECT}.web.app"
fi
