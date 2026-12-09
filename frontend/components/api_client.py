"""HTTP client for communicating with the OpsLens FastAPI backend."""

from __future__ import annotations

import os
from typing import Any

import httpx


class OpsLensClientError(RuntimeError):
    """Base error raised by OpsLensAPIClient."""


class BackendUnavailableError(OpsLensClientError):
    """Raised when the FastAPI backend cannot be reached."""


class RequestTimeoutError(OpsLensClientError):
    """Raised when a backend request exceeds the configured timeout."""


class APIRequestError(OpsLensClientError):
    """Raised when the backend returns a 4xx or 5xx error response."""

    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"API error ({status_code}): {detail}")


class OpsLensAPIClient:
    """Typed wrapper around OpsLens FastAPI endpoints with resilient error handling."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout_seconds: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        resolved_url = base_url or os.getenv("API_BASE_URL", "http://localhost:8000")
        self.base_url = resolved_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        timeout = kwargs.pop("timeout", self.timeout_seconds)
        try:
            with httpx.Client(
                base_url=self.base_url,
                timeout=timeout,
                transport=self._transport,
            ) as client:
                response = client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise RequestTimeoutError(
                f"Request to {path} timed out after {timeout:.0f}s. "
                "The backend may still be processing a long-running operation."
            ) from exc
        except httpx.RequestError as exc:
            raise BackendUnavailableError(
                f"Unable to connect to OpsLens backend at {self.base_url}. "
                "Verify FastAPI is running (e.g. `opslens-api`)."
            ) from exc

        if response.status_code >= 400:
            detail = response.text
            try:
                payload = response.json()
                if isinstance(payload, dict) and "detail" in payload:
                    detail = str(payload["detail"])
            except ValueError:
                pass
            raise APIRequestError(response.status_code, detail)

        if not response.content:
            return {}
        return response.json()

    def health_check(self) -> dict[str, Any]:
        return self._request("GET", "/health", timeout=5.0)

    def load_sample_data(self, reset: bool = True) -> dict[str, Any]:
        return self._request("POST", "/api/data/load-sample", params={"reset": reset})

    def upload_activities_csv(
        self,
        filename: str,
        content_bytes: bytes,
        replace_existing: bool = False,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/activities/upload",
            params={"replace_existing": replace_existing},
            files={"file": (filename, content_bytes, "text/csv")},
        )

    def get_overview(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        top_n: int = 3,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"top_n": top_n}
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        return self._request("GET", "/api/analytics/overview", params=params)

    def get_workflows(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        task_name: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        if task_name:
            params["task_name"] = task_name
        return self._request("GET", "/api/analytics/workflows", params=params)

    def get_recommendations(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        top_n: int = 3,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"top_n": top_n}
        if start_date:
            body["start_date"] = start_date
        if end_date:
            body["end_date"] = end_date
        return self._request("POST", "/api/agents/recommendations", json=body, timeout=60.0)

    def decide_recommendation(
        self,
        task_name: str,
        recommended_automation: str,
        approved: bool,
        reviewer_note: str | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/agents/recommendations/decision",
            json={
                "task_name": task_name,
                "recommended_automation": recommended_automation,
                "approved": approved,
                "reviewer_note": reviewer_note,
            },
        )

    def list_tickets(self, status: str | None = None) -> list[dict[str, Any]]:
        params = {"status": status} if status else None
        return self._request("GET", "/api/tickets", params=params)

    def create_ticket(
        self,
        description: str,
        ticket_id: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"description": description}
        if ticket_id:
            payload["ticket_id"] = ticket_id
        return self._request("POST", "/api/tickets", json=payload)

    def propose_ticket(self, ticket_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/tickets/{ticket_id}/propose", timeout=60.0)

    def approve_ticket(
        self,
        ticket_id: str,
        category: str,
        priority: str,
        assigned_team: str,
        approved: bool,
        rationale: str | None = None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/api/tickets/{ticket_id}/approve",
            json={
                "category": category,
                "priority": priority,
                "assigned_team": assigned_team,
                "approved": approved,
                "rationale": rationale,
                "thread_id": thread_id,
            },
        )

    def list_logs(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/logs")

    def get_automation_metrics(self) -> dict[str, Any]:
        return self._request("GET", "/api/automation/metrics")

    def list_mcp_tools(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/mcp/tools")

