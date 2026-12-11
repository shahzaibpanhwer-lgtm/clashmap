"""Cloud Tasks: analyses as a queue, so the web tier can scale out.

With ``JOB_QUEUE=thread`` (the default) an analysis runs in a thread of the
instance that accepted it, which is why that deployment keeps Cloud Run at
one instance. With ``JOB_QUEUE=cloudtasks`` the API only records the analysis
and enqueues a task; Cloud Tasks then calls ``POST /api/internal/run/{id}`` on
the service, signed with an OIDC token for the service's own account, and the
analysis runs inside that request on whichever instance receives it.

The queue, not the instance count, now sets how many analyses run at once
(``--max-concurrent-dispatches``), which is what the shared Gemini quota needs.
Cloud Run can add instances for page loads, polls and questions, while state
lives in Firestore and Cloud Storage. A task delivered twice is harmless: the
worker only starts an analysis that is still PENDING.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Protocol

from backend.config import Settings

logger = logging.getLogger("clashmap.tasks")

RUN_PATH = "/api/internal/run/{analysis_id}"
#: Cloud Tasks allows an HTTP task at most 30 minutes; analyses take 1 to 7.
DISPATCH_DEADLINE_S = 1800


class TaskQueue(Protocol):
    def enqueue(self, analysis_id: str, mode: str, topic: str | None, base_url: str) -> None: ...


class CloudTasksQueue:
    """Enqueues one HTTP task per analysis."""

    def __init__(self, settings: Settings, client: Any = None) -> None:
        self.settings = settings
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            from google.cloud import tasks_v2  # optional dependency: the gcp extra

            self._client = tasks_v2.CloudTasksClient()
        return self._client

    def target(self, analysis_id: str, base_url: str) -> tuple[str, str]:
        """The URL a task calls, and the audience its token is minted for."""
        service = (self.settings.service_url or base_url).rstrip("/")
        return service + RUN_PATH.format(analysis_id=analysis_id), service

    def enqueue(self, analysis_id: str, mode: str, topic: str | None, base_url: str) -> None:
        s = self.settings
        url, audience = self.target(analysis_id, base_url)
        parent = self.client.queue_path(s.gcp_project_id, s.cloud_tasks_location, s.cloud_tasks_queue)
        task = {
            "http_request": {
                "http_method": "POST",
                "url": url,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"mode": mode, "topic": topic}).encode(),
                "oidc_token": {
                    "service_account_email": s.tasks_service_account,
                    "audience": audience,
                },
            },
            "dispatch_deadline": {"seconds": DISPATCH_DEADLINE_S},
        }
        self.client.create_task(parent=parent, task=task)
        logger.info("queued %s analysis %s on %s", mode, analysis_id, s.cloud_tasks_queue)


def google_token_verifier(settings: Settings) -> Callable[[str, str], bool]:
    """Accept only Google-signed OIDC tokens for the tasks service account."""

    def verify(token: str, audience: str) -> bool:
        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token

        try:
            claims = id_token.verify_oauth2_token(token, google_requests.Request(), audience)
        except ValueError as exc:
            logger.warning("rejected a task token: %s", exc)
            return False
        return (
            claims.get("email") == settings.tasks_service_account
            and bool(claims.get("email_verified"))
        )

    return verify
