"""ClashMap HTTP API.

    uvicorn backend.app.main:app --reload --port 8000

Everything is under ``/api`` so Firebase Hosting can rewrite ``/api/**`` to
Cloud Run and serve the frontend from the same origin.

An analysis is asynchronous: ``POST`` returns 202 with an id at once, the
pipeline runs in the background, and the stored result is updated when each
agent starts and finishes. Clients poll ``GET /api/analyses/{id}``.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Literal

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.app.jobs import JobRunner
from backend.app.replay import RECORDINGS_DIR, load_recording, recording_path, replay
from backend.app.tasks import CloudTasksQueue, TaskQueue, google_token_verifier
from backend.config import Settings, get_settings
from backend.ingest.parsers import UnsupportedDocument, parse_bytes
from backend.ingest.sample_data import available_topics, load_sample
from backend.models.schemas import (
    AnalysisResult,
    AnalysisStatus,
    IngestedDocument,
    TraceStep,
)
from backend.agents.ask import Answer, SourceQA
from backend.audit.answer import MAX_ANSWER_CHARS, AnswerCheck, check_answer
from backend.audit.coverage import check_coverage
from backend.pipeline.orchestrator import Pipeline
from backend.report.export import to_html, to_markdown
from backend.storage import AnalysisStore, AnalysisSummary, InvalidId, get_store
from backend.storage.local import safe_filename

logger = logging.getLogger("clashmap.api")


class Accepted(BaseModel):
    analysis_id: str
    status: AnalysisStatus
    mode: Literal["live", "replay"]


class TraceView(BaseModel):
    analysis_id: str
    status: AnalysisStatus
    trace: list[TraceStep]


class SampleInfo(BaseModel):
    topic: str
    replay_available: bool


class RunTask(BaseModel):
    """The body of a Cloud Tasks call to the worker endpoint."""

    mode: Literal["live", "replay"]
    topic: str | None = None


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class CheckRequest(BaseModel):
    answer: str = Field(min_length=10, max_length=MAX_ANSWER_CHARS)


class Health(BaseModel):
    status: str
    storage: str
    api_key_configured: bool
    gemini_backend: str
    llm_ready: bool
    models: dict[str, str]


def create_app(
    settings: Settings | None = None,
    *,
    store: AnalysisStore | None = None,
    pipeline_factory: Callable[[], Pipeline] | None = None,
    runner: JobRunner | None = None,
    recordings_dir: Path = RECORDINGS_DIR,
    sleep: Callable[[float], None] = time.sleep,
    static_dir: Path | None = None,
    task_queue: TaskQueue | None = None,
    verify_task_token: Callable[[str, str], bool] | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    static_dir = static_dir if static_dir is not None else settings.static_dir
    store = store or get_store(settings)
    runner = runner or JobRunner(settings.max_parallel_analyses)
    queue_mode = settings.job_queue.strip().lower()
    if queue_mode not in ("thread", "cloudtasks"):
        raise ValueError(f"JOB_QUEUE must be 'thread' or 'cloudtasks', not {queue_mode!r}")
    if queue_mode == "cloudtasks":
        task_queue = task_queue or CloudTasksQueue(settings)
        verify_task_token = verify_task_token or google_token_verifier(settings)
    else:
        task_queue = None
    _pipeline: list[Pipeline] = []

    _asker: list[SourceQA] = []

    def asker() -> SourceQA:
        if not _asker:
            _asker.append(SourceQA(pipeline().provider, settings))
        return _asker[0]

    def pipeline() -> Pipeline:
        # Built on first live use, so a replay-only server needs no API key.
        if not _pipeline:
            _pipeline.append(pipeline_factory() if pipeline_factory else Pipeline(settings=settings))
        return _pipeline[0]

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        _fail_interrupted(store)
        yield
        runner.shutdown()

    app = FastAPI(title="ClashMap", version="0.4.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    # -- jobs ------------------------------------------------------------------

    def run_live(analysis_id: str, documents: list[IngestedDocument], topic: str | None) -> None:
        try:
            pipeline().run(
                documents, analysis_id=analysis_id, topic=topic, on_update=store.save_result
            )
        except Exception as exc:  # noqa: BLE001 - never leave a run stuck RUNNING
            logger.exception("analysis %s crashed", analysis_id)
            _mark_failed(store, analysis_id, f"{type(exc).__name__}: {exc}")

    def run_replay(analysis_id: str, topic: str) -> None:
        try:
            recording = load_recording(topic, recordings_dir)
            replay(recording, analysis_id, store.save_result,
                   seconds=settings.replay_seconds, sleep=sleep)
        except Exception as exc:  # noqa: BLE001
            logger.exception("replay %s crashed", analysis_id)
            _mark_failed(store, analysis_id, f"{type(exc).__name__}: {exc}")

    def dispatch(analysis_id: str, mode: str, topic: str | None, base_url: str,
                 documents: list[IngestedDocument] | None = None) -> None:
        """Run the analysis here, or hand it to the queue."""
        if task_queue is not None:
            try:
                task_queue.enqueue(analysis_id, mode, topic, base_url)
            except Exception as exc:  # noqa: BLE001
                logger.exception("could not queue %s", analysis_id)
                _mark_failed(store, analysis_id, f"Could not queue the analysis: {type(exc).__name__}")
                raise HTTPException(503, "The analysis queue is unavailable. Try again shortly.") from exc
        elif mode == "live":
            runner.submit(run_live, analysis_id, documents, topic)
        else:
            runner.submit(run_replay, analysis_id, topic)

    def start_live(documents: list[IngestedDocument], topic: str | None, base_url: str) -> Accepted:
        if not settings.llm_ready:
            raise HTTPException(
                503, f"{settings.llm_not_ready_reason} "
                     "A recorded sample can still be replayed (mode=replay).",
            )
        analysis_id = _new_id()
        store.save_documents(analysis_id, documents)
        store.save_result(AnalysisResult(
            analysis_id=analysis_id, status=AnalysisStatus.PENDING, topic=topic,
            documents=[d.meta for d in documents],
        ))
        dispatch(analysis_id, "live", topic, base_url, documents)
        return Accepted(analysis_id=analysis_id, status=AnalysisStatus.PENDING, mode="live")

    # -- routes ----------------------------------------------------------------

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        return Health(
            status="ok",
            storage=store.name,
            api_key_configured=settings.has_api_key,
            gemini_backend="vertex" if settings.use_vertex else "api_key",
            llm_ready=settings.llm_ready,
            models={
                "extractor": settings.extractor_model,
                "aligner": settings.aligner_model,
                "judge": settings.judge_model,
                "verifier": settings.verifier_model,
                "reporter": settings.reporter_model,
                "embedding": settings.embedding_model,
            },
        )

    @app.get("/api/samples", response_model=list[SampleInfo])
    def samples() -> list[SampleInfo]:
        return [
            SampleInfo(topic=t, replay_available=_has_recording(t, recordings_dir))
            for t in available_topics()
        ]

    @app.post("/api/analyses", status_code=202, response_model=Accepted)
    async def create_analysis(request: Request, files: list[UploadFile] = File(...)) -> Accepted:
        if not 2 <= len(files) <= settings.max_documents:
            raise HTTPException(
                422, f"Upload between 2 and {settings.max_documents} documents "
                     f"(got {len(files)})."
            )
        limit = int(settings.max_upload_mb * 1024 * 1024)
        documents: list[IngestedDocument] = []
        raw: list[tuple[str, bytes]] = []
        used: set[str] = set()
        for n, upload in enumerate(files, 1):
            name = safe_filename(upload.filename or f"document{n}.txt")
            data = await upload.read(limit + 1)
            if len(data) > limit:
                raise HTTPException(413, f"{name} is larger than {settings.max_upload_mb:g} MB.")
            if not data.strip():
                raise HTTPException(422, f"{name} is empty.")
            doc_id = _doc_id(name, used, n)
            try:
                document = parse_bytes(data, filename=name, doc_id=doc_id)
            except UnsupportedDocument as exc:
                raise HTTPException(422, str(exc)) from exc
            except Exception as exc:  # noqa: BLE001 - a broken file is a client error
                raise HTTPException(422, f"{name} could not be read: {exc}") from exc
            if not document.paragraphs:
                raise HTTPException(422, f"{name} contains no readable text.")
            documents.append(document)
            raw.append((name, data))

        # Raw uploads are kept for the record; the worker reads the parsed
        # documents, which start_live saves before anything is dispatched.
        accepted = start_live(documents, topic=None, base_url=str(request.base_url))
        for name, data in raw:
            store.save_upload(accepted.analysis_id, name, data)
        return accepted

    @app.post("/api/analyses/sample/{topic}", status_code=202, response_model=Accepted)
    def create_sample_analysis(
        request: Request, topic: str, mode: Literal["live", "replay"] = Query("live")
    ) -> Accepted:
        if topic not in available_topics():
            raise HTTPException(404, f"Unknown sample topic {topic!r}.")
        if mode == "live":
            return start_live(load_sample(topic), topic=topic, base_url=str(request.base_url))

        recording = _safe_load(topic, recordings_dir)
        if recording is None:
            raise HTTPException(
                404, f"No recorded run for {topic!r}. Record one with "
                     f"`python -m backend.scripts.record_demo --topic {topic}`."
            )
        analysis_id = _new_id()
        store.save_documents(analysis_id, recording.documents)
        store.save_result(AnalysisResult(
            analysis_id=analysis_id, status=AnalysisStatus.PENDING, topic=topic,
            documents=recording.result.documents, mode="replay",
            replay_of=recording.result.analysis_id,
        ))
        dispatch(analysis_id, "replay", topic, str(request.base_url))
        return Accepted(analysis_id=analysis_id, status=AnalysisStatus.PENDING, mode="replay")

    @app.post("/api/internal/run/{analysis_id}", include_in_schema=False)
    def run_task(analysis_id: str, body: RunTask, request: Request) -> dict[str, str]:
        """The worker: Cloud Tasks calls this; the analysis runs inside the request."""
        if task_queue is None or verify_task_token is None:
            raise HTTPException(404, "Not found.")
        auth = request.headers.get("authorization", "")
        token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
        # The audience the queue minted the token for: this service's URL.
        audience = (settings.service_url or str(request.base_url)).rstrip("/")
        if not token or not verify_task_token(token, audience):
            raise HTTPException(403, "Only the analysis queue may call this.")
        result = _require(store, analysis_id)
        if result.status != AnalysisStatus.PENDING:
            # A redelivered task: the analysis already started or finished.
            return {"analysis_id": analysis_id, "status": result.status.value, "ran": "no"}
        if body.mode == "live":
            documents = _documents(store, analysis_id)
            if not documents:
                _mark_failed(store, analysis_id, "The uploaded documents were not found.")
            else:
                run_live(analysis_id, documents, body.topic)
        else:
            run_replay(analysis_id, body.topic or result.topic or "")
        final = _require(store, analysis_id)
        return {"analysis_id": analysis_id, "status": final.status.value, "ran": "yes"}

    @app.get("/api/analyses", response_model=list[AnalysisSummary])
    def list_analyses(limit: int = Query(50, ge=1, le=200)) -> list[AnalysisSummary]:
        return store.list_results(limit)

    @app.get("/api/analyses/{analysis_id}", response_model=AnalysisResult)
    def get_analysis(analysis_id: str) -> AnalysisResult:
        return _require(store, analysis_id)

    @app.get("/api/analyses/{analysis_id}/trace", response_model=TraceView)
    def get_trace(analysis_id: str) -> TraceView:
        result = _require(store, analysis_id)
        return TraceView(analysis_id=analysis_id, status=result.status, trace=result.trace)

    @app.get("/api/analyses/{analysis_id}/documents", response_model=list[IngestedDocument])
    def get_documents(analysis_id: str) -> list[IngestedDocument]:
        documents = _documents(store, analysis_id)
        if documents is None:
            raise HTTPException(404, "No documents stored for this analysis.")
        return documents

    @app.post("/api/analyses/{analysis_id}/ask", response_model=Answer)
    def ask(analysis_id: str, body: AskRequest) -> Answer:
        """Answer a question from this analysis's documents, with verbatim citations."""
        result = _require(store, analysis_id)
        documents = _documents(store, analysis_id)
        if not documents:
            raise HTTPException(404, "No documents stored for this analysis.")
        if not settings.llm_ready:
            raise HTTPException(503, f"{settings.llm_not_ready_reason} Questions need a live model.")
        try:
            return asker().ask(body.question, result, documents)
        except Exception as exc:  # noqa: BLE001 - report, do not crash the request
            logger.exception("ask failed for %s", analysis_id)
            raise HTTPException(502, f"The model could not answer just now ({type(exc).__name__}). "
                                     "Try again in a minute.") from exc

    @app.post("/api/analyses/{analysis_id}/check", response_model=AnswerCheck)
    def check(analysis_id: str, body: CheckRequest) -> AnswerCheck:
        """Check another AI's answer: is each quote and figure in the sources it names?

        Deterministic, no model call, so it works on replays and without a key.
        """
        result = _require(store, analysis_id)
        documents = _documents(store, analysis_id)
        if not documents:
            raise HTTPException(404, "No documents stored for this analysis.")
        checked = check_answer(body.answer, documents)
        checked.coverage = check_coverage(body.answer, result.findings, result.claims)
        return checked

    def _finished(analysis_id: str) -> AnalysisResult:
        result = _require(store, analysis_id)
        if result.status != AnalysisStatus.COMPLETE:
            raise HTTPException(409, "The report is ready once the analysis is complete.")
        return result

    @app.get("/api/analyses/{analysis_id}/report.md", response_class=PlainTextResponse)
    def report_markdown(analysis_id: str) -> PlainTextResponse:
        """The verified report as Markdown, downloaded as a file."""
        result = _finished(analysis_id)
        return PlainTextResponse(
            to_markdown(result),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="clashmap-{analysis_id}.md"'},
        )

    @app.get("/api/analyses/{analysis_id}/report.html", response_class=HTMLResponse)
    def report_html(analysis_id: str) -> HTMLResponse:
        """The same report as a printable page; ?print opens the print dialog (Save as PDF)."""
        return HTMLResponse(to_html(_finished(analysis_id)))

    @app.get(
        "/api/analyses/{analysis_id}/documents/{doc_id}", response_model=IngestedDocument
    )
    def get_document(analysis_id: str, doc_id: str) -> IngestedDocument:
        for document in _documents(store, analysis_id) or []:
            if document.meta.doc_id == doc_id:
                return document
        raise HTTPException(404, f"No document {doc_id!r} in this analysis.")

    # -- the web app -----------------------------------------------------------
    # In the container the built frontend sits beside the API, so one Cloud Run
    # service serves both from one origin. Mounted last: /api routes win.
    if (static_dir / "index.html").is_file():
        app.mount("/", WebApp(directory=static_dir, html=True), name="web")
    return app


class WebApp(StaticFiles):
    """The built frontend. Vite names assets by content hash, so they can be
    cached for a year; index.html must always be revalidated to pick up a
    new deploy."""

    async def get_response(self, path: str, scope):  # type: ignore[override]
        response = await super().get_response(path, scope)
        request_path = scope.get("path", "").lstrip("/")
        if (
            response.status_code == 200
            and (path.startswith("assets/") or request_path.startswith("assets/"))
        ):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers.setdefault("Cache-Control", "no-cache")
        return response


# -- helpers -----------------------------------------------------------------


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


_SLUG = re.compile(r"[^a-z0-9]+")


def _doc_id(filename: str, used: set[str], n: int) -> str:
    """A short, unique, id-safe doc id from the filename (claim ids build on it)."""
    base = _SLUG.sub("_", Path(filename).stem.lower()).strip("_")[:40] or f"doc{n}"
    doc_id, k = base, 2
    while doc_id in used:
        doc_id, k = f"{base}_{k}", k + 1
    used.add(doc_id)
    return doc_id


def _require(store: AnalysisStore, analysis_id: str) -> AnalysisResult:
    try:
        result = store.get_result(analysis_id)
    except InvalidId:
        result = None
    if result is None:
        raise HTTPException(404, f"No analysis {analysis_id!r}.")
    return result


def _documents(store: AnalysisStore, analysis_id: str) -> list[IngestedDocument] | None:
    try:
        return store.get_documents(analysis_id)
    except InvalidId:
        return None


def _has_recording(topic: str, directory: Path) -> bool:
    try:
        return recording_path(topic, directory).exists()
    except InvalidId:
        return False


def _safe_load(topic: str, directory: Path):
    try:
        return load_recording(topic, directory)
    except InvalidId:
        return None


def _mark_failed(store: AnalysisStore, analysis_id: str, error: str) -> None:
    result = store.get_result(analysis_id)
    if result is None:
        result = AnalysisResult(analysis_id=analysis_id)
    result.status = AnalysisStatus.FAILED
    result.error = error
    store.save_result(result)


def _fail_interrupted(store: AnalysisStore) -> None:
    """A run still RUNNING at startup was cut off by a restart; say so.

    Only for the local store, where this process is the only one that could
    be running it. A shared store (Phase 6) needs a lease instead.
    """
    if store.name != "local":
        return
    for summary in store.list_results(limit=1000):
        if summary.status in (AnalysisStatus.PENDING, AnalysisStatus.RUNNING):
            _mark_failed(store, summary.analysis_id,
                         "Interrupted: the server restarted while this analysis ran.")


app = create_app()
