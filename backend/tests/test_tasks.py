"""JOB_QUEUE=cloudtasks: enqueue on upload, run in the signed worker call."""

import json

import pytest
from fastapi.testclient import TestClient

from backend.app.jobs import InlineRunner
from backend.app.main import create_app
from backend.app.tasks import CloudTasksQueue
from backend.storage.local import LocalStore
from backend.tests.fakes import make_settings
from backend.tests.test_api import upload
from backend.tests.test_orchestrator import pipeline

SA = "clashmap-run@demo.iam.gserviceaccount.com"


class FakeTasksClient:
    def __init__(self):
        self.tasks = []

    def queue_path(self, project, location, queue):
        return f"projects/{project}/locations/{location}/queues/{queue}"

    def create_task(self, parent, task):
        self.tasks.append((parent, task))


def settings(tmp_path, **over):
    return make_settings(
        LOCAL_STORAGE_DIR=str(tmp_path), JOB_QUEUE="cloudtasks", GCP_PROJECT_ID="demo",
        TASKS_SERVICE_ACCOUNT=SA, SERVICE_URL="https://clashmap-xyz.a.run.app", **over,
    )


@pytest.fixture
def env(tmp_path):
    client = FakeTasksClient()
    s = settings(tmp_path)
    seen = []

    def verify(token, audience):
        seen.append((token, audience))
        return token == "good"

    app = create_app(
        s, store=LocalStore(tmp_path), runner=InlineRunner(),
        pipeline_factory=lambda: pipeline()[0], recordings_dir=tmp_path / "recordings",
        task_queue=CloudTasksQueue(s, client=client), verify_task_token=verify,
    )
    with TestClient(app) as http:
        yield http, client, seen


def test_an_upload_is_queued_not_run(env):
    http, client, _ = env
    aid = http.post("/api/analyses", files=[upload("a"), upload("b")]).json()["analysis_id"]
    assert http.get(f"/api/analyses/{aid}").json()["status"] == "PENDING"

    (parent, task), = client.tasks
    assert parent == "projects/demo/locations/us-central1/queues/clashmap-analyses"
    request = task["http_request"]
    assert request["url"] == f"https://clashmap-xyz.a.run.app/api/internal/run/{aid}"
    assert request["oidc_token"] == {"service_account_email": SA,
                                     "audience": "https://clashmap-xyz.a.run.app"}
    assert json.loads(request["body"]) == {"mode": "live", "topic": None}


def test_the_signed_worker_call_runs_it_once(env):
    http, client, seen = env
    aid = http.post("/api/analyses", files=[upload("a"), upload("b")]).json()["analysis_id"]
    body = json.loads(client.tasks[0][1]["http_request"]["body"])
    headers = {"Authorization": "Bearer good"}

    first = http.post(f"/api/internal/run/{aid}", json=body, headers=headers)
    assert first.json() == {"analysis_id": aid, "status": "COMPLETE", "ran": "yes"}
    assert seen[-1] == ("good", "https://clashmap-xyz.a.run.app")
    again = http.post(f"/api/internal/run/{aid}", json=body, headers=headers)
    assert again.json()["ran"] == "no"  # a redelivered task does not run twice


def test_the_worker_refuses_unsigned_calls(env):
    http, _, _ = env
    aid = http.post("/api/analyses", files=[upload("a"), upload("b")]).json()["analysis_id"]
    for headers in ({}, {"Authorization": "Bearer forged"}):
        r = http.post(f"/api/internal/run/{aid}", json={"mode": "live"}, headers=headers)
        assert r.status_code == 403
    assert http.get(f"/api/analyses/{aid}").json()["status"] == "PENDING"


def test_a_queue_outage_fails_the_analysis_visibly(tmp_path):
    class Down(FakeTasksClient):
        def create_task(self, parent, task):
            raise RuntimeError("queue down")

    s = settings(tmp_path)
    app = create_app(s, store=LocalStore(tmp_path), runner=InlineRunner(),
                     recordings_dir=tmp_path / "recordings",
                     task_queue=CloudTasksQueue(s, client=Down()), verify_task_token=lambda t, a: True)
    with TestClient(app) as http:
        r = http.post("/api/analyses", files=[upload("a"), upload("b")])
        assert r.status_code == 503
        (summary,) = http.get("/api/analyses").json()
        assert summary["status"] == "FAILED"


def test_in_thread_mode_the_worker_endpoint_does_not_exist(tmp_path):
    app = create_app(make_settings(LOCAL_STORAGE_DIR=str(tmp_path)), store=LocalStore(tmp_path),
                     runner=InlineRunner(), recordings_dir=tmp_path / "recordings")
    with TestClient(app) as http:
        assert http.post("/api/internal/run/abc123", json={"mode": "live"}).status_code == 404


def test_an_unknown_queue_mode_is_refused(tmp_path):
    with pytest.raises(ValueError, match="JOB_QUEUE"):
        create_app(make_settings(LOCAL_STORAGE_DIR=str(tmp_path), JOB_QUEUE="celery"),
                   store=LocalStore(tmp_path), runner=InlineRunner())
