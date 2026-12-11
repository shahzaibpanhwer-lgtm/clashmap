"""Runtime configuration, loaded from environment / .env.

Model names are deliberately NOT hardcoded in agent code -- Gemini model IDs
change often. Run ``python -m backend.scripts.list_models`` to see what your
key actually serves, then set these.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_ROOT = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # -- credentials -------------------------------------------------------
    # How Gemini is reached. "api_key": the Gemini Developer API with
    # GEMINI_API_KEY (AI Studio). "vertex": Vertex AI on Google Cloud, signed in
    # with Application Default Credentials (on Cloud Run, the service account),
    # so no key exists to leak. Vertex needs GCP_PROJECT_ID.
    gemini_backend: str = Field(default="api_key", alias="GEMINI_BACKEND")
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gcp_project_id: str = Field(default="", alias="GCP_PROJECT_ID")
    # "global" serves the newest Gemini models; pick a region for data residency.
    vertex_location: str = Field(default="global", alias="VERTEX_LOCATION")

    # -- models ------------------------------------------------------------
    # High-volume lane. These defaults work on a free-tier key;
    # with billing enabled, gemini-4-hydrogen / gemini-4-carbon are better.
    extractor_model: str = Field(default="gemini-3.5-flash-lite", alias="EXTRACTOR_MODEL")
    aligner_model: str = Field(default="gemini-3.5-flash-lite", alias="ALIGNER_MODEL")
    judge_model: str = Field(default="gemini-3.5-flash-lite", alias="JUDGE_MODEL")
    # Stronger model for the verifier: it must be able to overrule the judge.
    verifier_model: str = Field(
        default="gemini-3.6-flash", alias="VERIFIER_MODEL"
    )
    reporter_model: str = Field(default="gemini-3.6-flash", alias="REPORTER_MODEL")
    # "Ask the sources" answers questions after a run: frequent, short calls,
    # so it uses the high-volume model rather than spending the verifier's quota.
    ask_model: str = Field(default="gemini-3.5-flash-lite", alias="ASK_MODEL")
    embedding_model: str = Field(default="gemini-embedding-2", alias="EMBEDDING_MODEL")
    embedding_dim: int = Field(default=768, alias="EMBEDDING_DIM")

    # -- pipeline tuning ---------------------------------------------------
    # Tuned on the labelled corpus: every ground-truth pair scored >= 0.864,
    # while only 6% of all cross-document pairs cleared 0.85. 0.82 keeps a
    # margin below the weakest true pair. Loose values (0.72) retain most of
    # the pairs and throw away the point of blocking.
    align_similarity_threshold: float = Field(
        default=0.82, alias="ALIGN_SIMILARITY_THRESHOLD"
    )
    align_top_k: int = Field(
        default=4,
        alias="ALIGN_TOP_K",
        description="Neighbours considered per claim, per other document.",
    )
    numeric_tolerance: float = Field(
        default=0.02,
        alias="NUMERIC_TOLERANCE",
        description="Relative gap below which two figures count as agreeing.",
    )
    # The verifier's second look. Below this confidence, or when it says the
    # context shown is not enough, it re-reads each source with this many
    # paragraphs either side of the quote and rules again.
    verifier_recheck_below: float = Field(default=0.7, alias="VERIFIER_RECHECK_BELOW")
    verifier_wide_context: int = Field(default=3, alias="VERIFIER_WIDE_CONTEXT")
    max_documents: int = Field(default=4, alias="MAX_DOCUMENTS")
    max_concurrency: int = Field(default=4, alias="MAX_CONCURRENCY")

    # -- resilience --------------------------------------------------------
    llm_max_attempts: int = Field(default=6, alias="LLM_MAX_ATTEMPTS")
    llm_max_sleep: float = Field(default=90.0, alias="LLM_MAX_SLEEP")
    # Requests per minute, per model. Defaults are the free-tier quotas this
    # project was built against; raise them if billing is enabled.
    model_rpm: str = Field(
        default="gemini-3.5-flash-lite:15,gemini-3.1-flash-lite:15,gemini-3.6-flash:5,gemini-embedding-2:100",
        alias="MODEL_RPM",
    )
    # When a model's DAILY quota runs out, use this one instead ("a>b,b>c").
    # Free tier allows gemini-3.6-flash only 20 requests a day.
    model_fallbacks: str = Field(
        default="gemini-3.6-flash>gemini-3.5-flash-lite,gemini-3.5-flash-lite>gemini-3.1-flash-lite",
        alias="MODEL_FALLBACKS",
    )
    default_rpm: int = Field(
        default=10,
        alias="DEFAULT_RPM",
        description="Limit for models not named in MODEL_RPM. 0 disables.",
    )
    # Base 2 over 6 attempts waits ~1 min in total: enough to outlast a typical
    # "model is experiencing high demand" 503 spike, which 1.5 (~20s) was not.
    llm_backoff_base: float = Field(default=2.0, alias="LLM_BACKOFF_BASE")
    llm_timeout_s: float = Field(default=120.0, alias="LLM_TIMEOUT_S")

    # -- storage -----------------------------------------------------------
    storage_backend: str = Field(
        default="local", alias="STORAGE_BACKEND", description="'local' or 'firestore'"
    )
    local_storage_dir: Path = Field(
        default=REPO_ROOT / ".data", alias="LOCAL_STORAGE_DIR"
    )
    gcs_bucket: str = Field(default="", alias="GCS_BUCKET")
    firestore_database: str = Field(default="(default)", alias="FIRESTORE_DATABASE")
    firestore_collection: str = Field(default="analyses", alias="FIRESTORE_COLLECTION")

    # -- app ---------------------------------------------------------------
    max_upload_mb: float = Field(default=10.0, alias="MAX_UPLOAD_MB")
    # Analyses run in the background; on the free tier two at once already
    # share one quota, so more would only make each slower.
    max_parallel_analyses: int = Field(default=2, alias="MAX_PARALLEL_ANALYSES")
    # Where analyses run. "thread": in this process (one instance). "cloudtasks":
    # through a Cloud Tasks queue that calls the service back, so Cloud Run can
    # run several instances (see backend/app/tasks.py).
    job_queue: str = Field(default="thread", alias="JOB_QUEUE")
    cloud_tasks_queue: str = Field(default="clashmap-analyses", alias="CLOUD_TASKS_QUEUE")
    cloud_tasks_location: str = Field(default="us-central1", alias="CLOUD_TASKS_LOCATION")
    # The account Cloud Tasks signs its calls as, and the only one the worker
    # endpoint accepts.
    tasks_service_account: str = Field(default="", alias="TASKS_SERVICE_ACCOUNT")
    # This service's own URL (the Cloud Run URL), the target of each task.
    # Falls back to the URL the upload arrived on.
    service_url: str = Field(default="", alias="SERVICE_URL")
    # A replay of a recorded run is compressed to about this many seconds.
    replay_seconds: float = Field(default=12.0, alias="REPLAY_SECONDS")
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173", alias="CORS_ORIGINS"
    )
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    # The built frontend (npm run build). Served at / when present, so a single
    # container serves the web app and the API from one origin.
    static_dir: Path = Field(default=REPO_ROOT / "frontend" / "dist", alias="STATIC_DIR")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def has_api_key(self) -> bool:
        return bool(self.gemini_api_key.strip())

    @property
    def use_vertex(self) -> bool:
        backend = self.gemini_backend.strip().lower()
        if backend not in ("api_key", "vertex"):
            raise ValueError(f"GEMINI_BACKEND must be 'api_key' or 'vertex', not {backend!r}")
        return backend == "vertex"

    @property
    def llm_ready(self) -> bool:
        """Whether a live analysis can reach Gemini with these settings."""
        if self.use_vertex:
            return bool(self.gcp_project_id.strip())
        return self.has_api_key

    @property
    def llm_not_ready_reason(self) -> str:
        if self.use_vertex:
            return "GEMINI_BACKEND=vertex needs GCP_PROJECT_ID on the server."
        return "GEMINI_API_KEY is not configured on the server."


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
