"""HTTP API tests: real app, real local store, scripted pipeline, inline jobs."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend.app.jobs import InlineRunner
from backend.app.main import _doc_id, create_app
from backend.app.replay import Recording, as_judged, replay, save_recording
from backend.models.schemas import AnalysisResult, AnalysisStatus
from backend.storage import LocalStore
from backend.tests.fakes import make_settings
from backend.tests.test_orchestrator import SOURCES, doc, pipeline


def upload(doc_id: str) -> tuple[str, tuple[str, bytes, str]]:
    source, published, price = SOURCES[doc_id]
    body = {"title": f"{source} outlook", "source": source, "published": published,
            "text": f"We expect gold to average {price} in 2027 in our base case scenario."}
    return ("files", (f"{doc_id}.json", json.dumps(body).encode(), "application/json"))


@pytest.fixture
def env(tmp_path):
    settings = make_settings(LOCAL_STORAGE_DIR=str(tmp_path), REPLAY_SECONDS=1)
    store = LocalStore(tmp_path)
    app = create_app(
        settings, store=store, pipeline_factory=lambda: pipeline()[0],
        runner=InlineRunner(), recordings_dir=tmp_path / "recordings",
        sleep=lambda s: None,
    )
    with TestClient(app) as client:
        yield client, store, tmp_path


def test_health_reports_storage_and_models(env):
    client, _, _ = env
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["storage"] == "local"
    assert body["api_key_configured"] is True
    assert body["gemini_backend"] == "api_key" and body["llm_ready"] is True
    assert set(body["models"]) >= {"judge", "verifier", "reporter"}


def test_vertex_without_a_project_refuses_live_runs_with_the_reason(tmp_path):
    settings = make_settings(
        LOCAL_STORAGE_DIR=str(tmp_path), GEMINI_BACKEND="vertex", GCP_PROJECT_ID=""
    )
    app = create_app(settings, store=LocalStore(tmp_path), runner=InlineRunner(),
                     recordings_dir=tmp_path / "recordings")
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["gemini_backend"] == "vertex" and health["llm_ready"] is False
        response = client.post("/api/analyses", files=[upload("a"), upload("b")])
    assert response.status_code == 503
    assert "GCP_PROJECT_ID" in response.json()["detail"]


def test_upload_runs_the_pipeline_to_a_complete_result(env):
    client, store, tmp_path = env
    response = client.post("/api/analyses", files=[upload("a"), upload("b")])
    assert response.status_code == 202, response.text
    accepted = response.json()
    assert accepted["mode"] == "live"

    result = client.get(f"/api/analyses/{accepted['analysis_id']}").json()
    assert result["status"] == "COMPLETE", result["error"]
    assert result["executive_summary"]
    assert [c["verifier_status"] for c in result["findings"]] == ["CONFIRMED"]
    assert result["matrix"][0]["cells"].keys() == {"a", "b"}

    uploads = tmp_path / "analyses" / accepted["analysis_id"] / "uploads"
    assert sorted(p.name for p in uploads.iterdir()) == ["a.json", "b.json"]


def test_trace_and_documents_endpoints(env):
    client, _, _ = env
    aid = client.post("/api/analyses", files=[upload("a"), upload("b")]).json()["analysis_id"]

    trace = client.get(f"/api/analyses/{aid}/trace").json()
    assert [s["agent"] for s in trace["trace"]] == [
        "ingest", "extractor", "aligner", "judge", "verifier", "reporter",
    ]
    assert all(s["status"] == "OK" for s in trace["trace"])

    documents = client.get(f"/api/analyses/{aid}/documents").json()
    assert [d["meta"]["doc_id"] for d in documents] == ["a", "b"]
    one = client.get(f"/api/analyses/{aid}/documents/b").json()
    assert one["meta"]["source_name"] == "Beta Capital"
    paragraph = one["paragraphs"][0]
    assert one["text"][paragraph["char_start"]:paragraph["char_end"]] == paragraph["text"]
    assert client.get(f"/api/analyses/{aid}/documents/zz").status_code == 404


def test_listing_shows_newest_first(env):
    client, _, _ = env
    first = client.post("/api/analyses", files=[upload("a"), upload("b")]).json()
    second = client.post("/api/analyses", files=[upload("b"), upload("c")]).json()
    listed = client.get("/api/analyses").json()
    assert [s["analysis_id"] for s in listed][:2] == [second["analysis_id"], first["analysis_id"]]
    assert listed[0]["counts"]["contradictions"] == 1


@pytest.mark.parametrize(
    "files, status, needle",
    [
        ([upload("a")], 422, "between 2 and 4"),
        ([upload("a")] * 5, 422, "between 2 and 4"),
        ([upload("a"), ("files", ("b.docx", b"PK..", "application/octet-stream"))],
         422, "unsupported type '.docx'"),
        ([upload("a"), ("files", ("b.txt", b"   \n ", "text/plain"))], 422, "is empty"),
        ([upload("a"), ("files", ("b.pdf", b"%PDF-1.4 not really", "application/pdf"))],
         422, "could not be read"),
    ],
)
def test_bad_uploads_are_refused_with_a_reason(env, files, status, needle):
    client, _, _ = env
    response = client.post("/api/analyses", files=files)
    assert response.status_code == status
    assert needle in response.json()["detail"]


def test_oversized_upload_is_refused(tmp_path):
    app = create_app(make_settings(LOCAL_STORAGE_DIR=str(tmp_path), MAX_UPLOAD_MB=0.0001),
                     store=LocalStore(tmp_path), pipeline_factory=lambda: pipeline()[0],
                     runner=InlineRunner())
    with TestClient(app) as client:
        response = client.post("/api/analyses", files=[upload("a"), upload("b")])
    assert response.status_code == 413


def test_unknown_or_malicious_ids_are_404(env):
    client, _, _ = env
    for path in ("/api/analyses/nothere", "/api/analyses/..%2F..%2Fetc",
                 "/api/analyses/nothere/trace", "/api/analyses/nothere/documents"):
        assert client.get(path).status_code == 404, path


def test_live_run_without_a_key_is_refused_but_replay_still_works(tmp_path):
    record(tmp_path)
    app = create_app(make_settings(LOCAL_STORAGE_DIR=str(tmp_path), GEMINI_API_KEY=""),
                     store=LocalStore(tmp_path), runner=InlineRunner(),
                     recordings_dir=tmp_path / "recordings", sleep=lambda s: None)
    with TestClient(app) as client:
        live = client.post("/api/analyses/sample/gold_2027")
        assert live.status_code == 503 and "replay" in live.json()["detail"]
        assert client.post("/api/analyses/sample/gold_2027?mode=replay").status_code == 202


def test_unknown_sample_topic_is_404(env):
    client, _, _ = env
    assert client.post("/api/analyses/sample/nope").status_code == 404


def test_samples_report_whether_a_replay_exists(env):
    client, _, tmp_path = env
    assert {"topic": "gold_2027", "replay_available": False} in client.get("/api/samples").json()
    record(tmp_path)
    assert {"topic": "gold_2027", "replay_available": True} in client.get("/api/samples").json()


def test_replay_without_a_recording_says_how_to_make_one(env):
    client, _, _ = env
    response = client.post("/api/analyses/sample/gold_2027?mode=replay")
    assert response.status_code == 404
    assert "record_demo" in response.json()["detail"]


# -- replay ------------------------------------------------------------------


def recorded_result() -> tuple[AnalysisResult, list]:
    pipe, _ = pipeline()
    documents = [doc("a"), doc("b")]
    return pipe.run(documents, analysis_id="rec0001", topic="gold_2027"), documents


def record(tmp_path) -> Recording:
    result, documents = recorded_result()
    recording = Recording(recorded_at=result.completed_at, topic="gold_2027",
                          result=result, documents=documents)
    save_recording(recording, tmp_path / "recordings")
    return recording


def test_replay_through_the_api_is_labelled_and_complete(env):
    client, _, tmp_path = env
    recording = record(tmp_path)
    accepted = client.post("/api/analyses/sample/gold_2027?mode=replay").json()
    assert accepted["mode"] == "replay"

    result = client.get(f"/api/analyses/{accepted['analysis_id']}").json()
    assert result["status"] == "COMPLETE"
    assert result["mode"] == "replay" and result["replay_of"] == "rec0001"
    assert result["findings"] == json.loads(recording.result.model_dump_json())["findings"]
    assert len(client.get(f"/api/analyses/{accepted['analysis_id']}/documents").json()) == 2


def test_replay_reveals_each_stage_in_order_and_shows_the_verifier_changing_findings():
    result, documents = recorded_result()
    # Make the verifier's effect visible: it downgraded the judge's call.
    (f,) = result.findings
    result.findings = [f.model_copy(update={
        "verifier_status": "DOWNGRADED", "contradiction_type": "TEMPORAL",
        "original_contradiction_type": "NUMERIC", "original_confidence": 0.9,
        "confidence": 0.7, "verifier_reason": "newer source updates",
    })]
    recording = Recording(recorded_at=result.completed_at, topic="t",
                          result=result, documents=documents)
    frames: list[AnalysisResult] = []
    waits: list[float] = []
    replay(recording, "new", lambda r: frames.append(r.model_copy(deep=True)),
           seconds=6, sleep=waits.append)

    # Every frame but the last (the final "complete" publish) advances the trace.
    running = [(fr.trace[-1].agent.value, fr.trace[-1].status) for fr in frames[:-1] if fr.trace]
    agents = ["ingest", "extractor", "aligner", "judge", "verifier", "reporter"]
    assert running == [x for a in agents for x in ((a, "RUNNING"), (a, "OK"))]
    assert len(waits) == 6 and all(w >= 0.4 for w in waits)

    after_judge = next(fr for fr in frames if fr.trace and fr.trace[-1].agent.value == "judge"
                       and fr.trace[-1].status == "OK")
    assert after_judge.findings[0].verifier_status == "NOT_CHECKED"
    assert after_judge.findings[0].contradiction_type == "NUMERIC"
    assert not after_judge.executive_summary

    final = frames[-1]
    assert final.status is AnalysisStatus.COMPLETE and final.mode == "replay"
    assert final.findings[0].contradiction_type == "TEMPORAL"
    assert final.trace[3].duration_ms == result.trace[3].duration_ms  # measured, kept


def test_as_judged_restores_the_judges_view():
    result, _ = recorded_result()
    (f,) = result.findings
    verified = f.model_copy(update={
        "verifier_status": "REJECTED", "original_confidence": 0.9, "confidence": 0.2,
    })
    (judged,) = as_judged([verified])
    assert judged.verifier_status == "NOT_CHECKED"
    assert judged.confidence == 0.9 and judged.contradiction_type == f.contradiction_type


# -- startup and helpers -------------------------------------------------------


def test_runs_cut_off_by_a_restart_are_marked_failed(tmp_path):
    store = LocalStore(tmp_path)
    store.save_result(AnalysisResult(analysis_id="stuck", status=AnalysisStatus.RUNNING))
    store.save_result(AnalysisResult(analysis_id="fine", status=AnalysisStatus.COMPLETE))
    app = create_app(make_settings(LOCAL_STORAGE_DIR=str(tmp_path)), store=store,
                     runner=InlineRunner())
    with TestClient(app):
        pass
    assert store.get_result("stuck").status is AnalysisStatus.FAILED
    assert "restarted" in store.get_result("stuck").error
    assert store.get_result("fine").status is AnalysisStatus.COMPLETE


def test_a_crashing_job_is_recorded_as_failed(tmp_path):
    class Broken:
        def run(self, *args, **kwargs):
            raise RuntimeError("boom")

    store = LocalStore(tmp_path)
    app = create_app(make_settings(LOCAL_STORAGE_DIR=str(tmp_path)), store=store,
                     pipeline_factory=Broken, runner=InlineRunner())
    with TestClient(app) as client:
        aid = client.post("/api/analyses", files=[upload("a"), upload("b")]).json()["analysis_id"]
        result = client.get(f"/api/analyses/{aid}").json()
    assert result["status"] == "FAILED" and "boom" in result["error"]


def test_doc_ids_are_safe_and_unique():
    used: set[str] = set()
    assert _doc_id("Q3 Outlook (final).pdf", used, 1) == "q3_outlook_final"
    assert _doc_id("q3-outlook-final.md", used, 2) == "q3_outlook_final_2"
    assert _doc_id("....txt", used, 3) == "doc3"


def _web_client(tmp_path, static_dir):
    app = create_app(make_settings(LOCAL_STORAGE_DIR=str(tmp_path)), store=LocalStore(tmp_path),
                     runner=InlineRunner(), static_dir=static_dir)
    return TestClient(app)


def test_serves_the_built_web_app_beside_the_api(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ClashMap</title>")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)")
    with _web_client(tmp_path, dist) as client:
        page = client.get("/")
        assert page.status_code == 200 and "ClashMap" in page.text
        assert page.headers["cache-control"] == "no-cache"
        asset = client.get("/assets/index-abc123.js")
        assert "immutable" in asset.headers["cache-control"]
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/analyses/nope").status_code == 404


def test_without_a_build_only_the_api_is_served(tmp_path):
    with _web_client(tmp_path, tmp_path / "no-dist") as client:
        assert client.get("/").status_code == 404
        assert client.get("/api/health").status_code == 200


def test_report_downloads_as_markdown_and_prints_as_html(env):
    client, _, _ = env
    aid = client.post("/api/analyses", files=[upload("a"), upload("b")]).json()["analysis_id"]

    md = client.get(f"/api/analyses/{aid}/report.md")
    assert md.status_code == 200
    assert md.headers["content-type"].startswith("text/markdown")
    assert f'filename="clashmap-{aid}.md"' in md.headers["content-disposition"]
    assert "## Contradictions" in md.text and "Confirmed by the verifier" in md.text

    page = client.get(f"/api/analyses/{aid}/report.html")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "Save as PDF" in page.text and "<h2>Contradictions</h2>" in page.text


def test_report_waits_for_a_complete_analysis(env):
    client, store, _ = env
    from backend.models.schemas import AnalysisResult, AnalysisStatus

    store.save_result(AnalysisResult(analysis_id="running01", status=AnalysisStatus.RUNNING))
    assert client.get("/api/analyses/running01/report.md").status_code == 409
    assert client.get("/api/analyses/nothere01/report.html").status_code == 404


def test_check_an_ai_answer_against_the_analysis_documents(env):
    client, _, _ = env
    analysis_id = client.post("/api/analyses", files=[upload("a"), upload("b")]).json()["analysis_id"]
    source_a, _, price_a = SOURCES["a"]
    answer = (
        f'{source_a} says "We expect gold to average {price_a} in 2027 in our base case".\n'
        f'{source_a} also says "Gold will double before the end of the decade, guaranteed".\n'
    )
    response = client.post(f"/api/analyses/{analysis_id}/check", json={"answer": answer})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [i["status"] for i in body["items"]] == ["verbatim", "not_found"]
    assert body["counts"]["not_found"] == 1
    assert body["sources"]["a"] == source_a
    # Each contradiction the analysis judged is listed, mentioned or not.
    result = client.get(f"/api/analyses/{analysis_id}").json()
    judged = [f["finding_id"] for f in result["findings"] if f["kind"] == "CONTRADICTION"]
    assert [c["finding_id"] for c in body["coverage"]] == judged

    assert client.post("/api/analyses/nope123/check", json={"answer": answer}).status_code == 404
    assert client.post(f"/api/analyses/{analysis_id}/check", json={"answer": "x"}).status_code == 422
