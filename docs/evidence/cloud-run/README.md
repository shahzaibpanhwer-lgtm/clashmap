# Proof: ClashMap is deployed on Google Cloud Run

[`cloud-run-service-and-health.png`](cloud-run-service-and-health.png) is a
Cloud Shell screenshot taken on 12 December 2026. The account that deployed it
is hidden. It shows three commands and their output:

1. `gcloud run services describe clashmap --region us-central1 --project gdp-event-mkxcax`
   - service `clashmap` created `2026-12-12T09:08:23Z` (2:08 PM PKT)
   - conditions `Ready`, `ConfigurationsReady` and `RoutesReady` all `True`
   - latest ready revision `clashmap-00002-6jb`
   - URL `https://clashmap-yzvxieys3a-uc.a.run.app`, the same service as
     `https://clashmap-684311129497.us-central1.run.app`
2. `gcloud run revisions list --service clashmap ...`
   - revision `clashmap-00001-1z2`, deployed 2026-12-12 09:08:23 UTC
   - revision `clashmap-00002-6jb`, deployed 2026-12-12 09:08:52 UTC, active
3. `curl -s https://clashmap-684311129497.us-central1.run.app/api/health`
   - `"storage":"firestore"`: results are saved in Firestore
   - `"gemini_backend":"api_key"`, `"llm_ready":true`: the Gemini key from
     Google AI Studio is read from Secret Manager
   - the Gemini model each agent uses

How it was deployed: [`deploy/deploy.sh`](../../../deploy/deploy.sh), run from
Cloud Shell with `PROJECT=gdp-event-mkxcax GEMINI_BACKEND=api_key JOB_QUEUE=thread`. The steps are in
[`DEPLOY.md`](../../../DEPLOY.md).
