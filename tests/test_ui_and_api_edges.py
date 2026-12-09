"""UI/API edge-case tests and full 6-step reviewer demo flow verification."""

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.database import create_db_engine, get_db, init_db
from backend.main import app
from frontend.components.api_client import (
    APIRequestError,
    BackendUnavailableError,
    OpsLensAPIClient,
    RequestTimeoutError,
)


@pytest.fixture()
def isolated_client(tmp_path: Path):
    """Create an isolated TestClient backed by a temporary SQLite DB."""
    db_path = tmp_path / "test_phase3.db"
    test_engine = create_db_engine(f"sqlite:///{db_path}")
    TestingSessionLocal = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    init_db(test_engine)

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app, raise_server_exceptions=True) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    test_engine.dispose()


def test_api_client_backend_unavailable_and_timeout():
    def _raise_connect_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    offline_client = OpsLensAPIClient(
        base_url="http://localhost:9999",
        transport=httpx.MockTransport(_raise_connect_error),
    )
    with pytest.raises(BackendUnavailableError, match="Unable to connect"):
        offline_client.health_check()

    def _raise_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out", request=request)

    slow_client = OpsLensAPIClient(
        base_url="http://localhost:8000",
        timeout_seconds=1.0,
        transport=httpx.MockTransport(_raise_timeout),
    )
    with pytest.raises(RequestTimeoutError, match="timed out"):
        slow_client.get_recommendations()


def test_api_client_invalid_upload_and_empty_results(isolated_client):
    # Empty DB returns empty analytics cleanly
    empty_ov = isolated_client.get("/api/analytics/overview").json()
    assert empty_ov["total_activities"] == 0
    assert empty_ov["top_opportunities"] == []
    assert empty_ov["cost_status"] == "unavailable"

    empty_wf = isolated_client.get("/api/analytics/workflows").json()
    assert empty_wf["total_activities"] == 0
    assert empty_wf["workflows"] == []

    # Wire OpsLensAPIClient directly to FastAPI TestClient via MockTransport
    def _asgi_bridge(request: httpx.Request) -> httpx.Response:
        resp = isolated_client.request(
            request.method,
            str(request.url.raw_path.decode("utf-8")),
            content=request.content,
            headers=dict(request.headers),
        )
        return httpx.Response(status_code=resp.status_code, content=resp.content, headers=dict(resp.headers))

    api_client = OpsLensAPIClient(
        base_url="http://testserver",
        transport=httpx.MockTransport(_asgi_bridge),
    )

    with pytest.raises(APIRequestError) as exc_info:
        api_client.upload_activities_csv("bad.csv", b"")
    assert exc_info.value.status_code == 400
    assert "empty" in exc_info.value.detail.lower()


def test_end_to_end_six_step_reviewer_demo(isolated_client):
    # Step 1: Load sample activity & ticket datasets
    loaded = isolated_client.post("/api/data/load-sample").json()
    assert loaded["activities_loaded"] == 150
    assert loaded["tickets_loaded"] == 36

    # Step 2: Inspect repeated tasks, time, and estimated cost
    workflows = isolated_client.get("/api/analytics/workflows").json()["workflows"]
    assert workflows[0]["task_name"] == "Support Ticket Triage & Routing"
    assert workflows[0]["frequency"] == 48
    assert workflows[0]["estimated_labor_cost"] > 0

    # Step 3: Generate AI workflow recommendation
    recs = isolated_client.post("/api/agents/recommendations", json={"top_n": 3}).json()
    assert recs["recommendations"][0]["task_name"] == "Support Ticket Triage & Routing"

    # Step 4: Approve the workflow recommendation
    rec_decision = isolated_client.post(
        "/api/agents/recommendations/decision",
        json={
            "task_name": recs["recommendations"][0]["task_name"],
            "recommended_automation": recs["recommendations"][0]["recommended_automation"],
            "approved": True,
        },
    ).json()
    assert rec_decision["status"] == "approved"

    # Step 5: Submit a sample ticket and review its classification
    created = isolated_client.post(
        "/api/tickets",
        json={"description": "Production dashboard returns 503 Service Unavailable during export."},
    ).json()
    proposal = isolated_client.post(f"/api/tickets/{created['ticket_id']}/propose").json()
    assert proposal["proposed_category"] == "Technical issue"
    assert proposal["proposed_team"] == "Technical Support"

    # Step 6: Approve assignment and verify ticket + log + metrics
    approved = isolated_client.post(
        f"/api/tickets/{created['ticket_id']}/approve",
        json={
            "category": proposal["proposed_category"],
            "priority": proposal["proposed_priority"],
            "assigned_team": proposal["proposed_team"],
            "approved": True,
            "rationale": proposal["rationale"],
            "thread_id": proposal["thread_id"],
        },
    ).json()
    assert approved["ticket"]["status"] == "assigned"
    assert approved["automation_log"]["status"] == "executed"
    assert approved["metrics"]["executed_count"] >= 1

