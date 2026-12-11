#!/usr/bin/env bash
# Deploy ClashMap to Google Cloud: Cloud Run (web app + API), Firestore
# (results), Cloud Storage (uploads), Secret Manager (Gemini key), and
# optionally Firebase Hosting in front.
#
#   PROJECT=my-project ./deploy/deploy.sh              # Cloud Run only
#   PROJECT=my-project ./deploy/deploy.sh --hosting    # + Firebase Hosting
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

step "Gemini API key in Secret Manager (${SECRET})"
if ! gcloud secrets describe "$SECRET" >/dev/null 2>&1; then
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
gcloud secrets add-iam-policy-binding "$SECRET" --member="serviceAccount:${SA}" \
  --role=roles/secretmanager.secretAccessor >/dev/null

step "Build and deploy to Cloud Run (Cloud Build builds the Dockerfile)"
# --no-cpu-throttling: an analysis runs in a background thread after the POST
# has returned; without it Cloud Run would freeze the CPU between requests.
# --max-instances 1: analyses share one Gemini quota, so more instances would
# not finish them sooner. Firestore holds all state, so this can be raised.
gcloud run deploy "$SERVICE" --source . --region "$REGION" \
  --service-account "$SA" --allow-unauthenticated \
  --no-cpu-throttling --cpu 1 --memory 1Gi \
  --min-instances 0 --max-instances 1 \
  --set-env-vars "STORAGE_BACKEND=firestore,GCP_PROJECT_ID=${PROJECT},GCS_BUCKET=${BUCKET}" \
  --set-secrets "GEMINI_API_KEY=${SECRET}:latest"

URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')"
step "Cloud Run is serving ${URL}"
curl -fsS "${URL}/api/health" && echo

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
