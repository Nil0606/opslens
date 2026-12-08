"""Tests for sample data loading, CSV validation, cost estimation, and analytics API."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.database import create_db_engine, get_db, init_db, load_sample_datasets
from backend.main import app
from backend.models import Employee


@pytest.fixture()
def client(tmp_path: Path):
    """Create a TestClient backed by an isolated temporary SQLite database."""
    db_path = tmp_path / "test_opslens.db"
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
        yield test_client, TestingSessionLocal
    app.dependency_overrides.clear()
    test_engine.dispose()


def test_health_and_sample_data_loading(client):
    test_client, _ = client
    resp = test_client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    load_resp = test_client.post("/api/data/load-sample")
    assert load_resp.status_code == 200
    payload = load_resp.json()
    assert payload["employees_loaded"] == 10
    assert payload["activities_loaded"] == 150
    assert payload["tickets_loaded"] == 36

    tickets_resp = test_client.get("/api/tickets")
    assert tickets_resp.status_code == 200
    assert len(tickets_resp.json()) == 36

    open_tickets_resp = test_client.get("/api/tickets", params={"status": "open"})
    assert open_tickets_resp.status_code == 200
    assert len(open_tickets_resp.json()) == 14


def test_workflow_analytics_ranking_and_scoring_factors(client):
    test_client, SessionCls = client
    with SessionCls() as db:
        load_sample_datasets(db, reset=True)

    overview = test_client.get("/api/analytics/overview")
    assert overview.status_code == 200
    ov = overview.json()
    assert ov["total_activities"] == 150
    assert ov["unique_tasks"] == 6
    assert ov["cost_status"] == "available"
    assert ov["estimated_labor_cost"] > 0
    assert len(ov["top_opportunities"]) == 3
    assert ov["top_opportunities"][0]["task_name"] == "Support Ticket Triage & Routing"
    assert ov["top_opportunities"][0]["rank"] == 1

    workflows = test_client.get("/api/analytics/workflows")
    assert workflows.status_code == 200
    wf_list = workflows.json()["workflows"]
    assert len(wf_list) == 6
    top = wf_list[0]
    factors = top["scoring_factors"]
    assert set(factors["weights"].keys()) == {"repetition", "time_spent", "predictability"}
    assert 0 <= top["opportunity_score"] <= 100
    assert "Frequency" in factors["rationale"]


def test_csv_validation_empty_and_missing_columns(client):
    test_client, _ = client

    empty_resp = test_client.post(
        "/api/activities/upload",
        files={"file": ("empty.csv", b"", "text/csv")},
    )
    assert empty_resp.status_code == 400
    assert "empty" in empty_resp.json()["detail"].lower()

    headers_only_resp = test_client.post(
        "/api/activities/upload",
        files={
            "file": (
                "headers.csv",
                b"employee_id,task_name,duration_minutes,tool_name,timestamp,outcome\n",
                "text/csv",
            )
        },
    )
    assert headers_only_resp.status_code == 400

    missing_col_csv = (
        b"employee_id,task_name,duration_minutes,timestamp\n"
        b"EMP-001,Password Reset,10,2026-12-01T10:00:00\n"
    )
    missing_resp = test_client.post(
        "/api/activities/upload",
        files={"file": ("missing.csv", missing_col_csv, "text/csv")},
    )
    assert missing_resp.status_code == 400
    assert "missing required csv columns" in missing_resp.json()["detail"].lower()


def test_csv_invalid_duration_duplicates_and_unknown_employee(client):
    test_client, SessionCls = client
    with SessionCls() as db:
        db.add(Employee(employee_id="EMP-001", name="Maya Lin", hourly_cost=60.0))
        db.commit()

    csv_payload = (
        "employee_id,task_name,duration_minutes,tool_name,timestamp,outcome\n"
        "EMP-001,Ticket Triage,30,Helpdesk,2026-12-01T09:00:00,completed\n"
        "EMP-001,Ticket Triage,30,Helpdesk,2026-12-01T09:00:00,completed\n"
        "EMP-001,Ticket Triage,-5,Helpdesk,2026-12-01T09:30:00,completed\n"
        "EMP-001,Ticket Triage,abc,Helpdesk,2026-12-01T10:00:00,completed\n"
        "EMP-999,Ticket Triage,15,Helpdesk,2026-12-01T11:00:00,completed\n"
    ).encode("utf-8")

    resp = test_client.post(
        "/api/activities/upload",
        files={"file": ("mixed.csv", csv_payload, "text/csv")},
    )
    assert resp.status_code == 200
    summary = resp.json()
    assert summary["rows_inserted"] == 2
    assert summary["duplicates_skipped"] == 1
    assert summary["invalid_rows_rejected"] == 2
    assert summary["unknown_employee_ids"] == ["EMP-999"]

    # Mixed rates: EMP-001 ($60/hr for 0.5h = $30) + EMP-999 (missing hourly rate)
    wf = test_client.get("/api/analytics/workflows").json()["workflows"][0]
    assert wf["frequency"] == 2
    assert wf["estimated_labor_cost"] == 30.0
    assert wf["cost_status"] == "partial"
    assert wf["missing_rate_records"] == 1
    assert "partial" in wf["cost_label"].lower()


def test_cost_estimates_missing_rate_zero_duration_and_mixed_rates(client):
    test_client, SessionCls = client
    with SessionCls() as db:
        db.add_all(
            [
                Employee(employee_id="EMP-A", name="Rate 40", hourly_cost=40.0),
                Employee(employee_id="EMP-B", name="Rate 80", hourly_cost=80.0),
                Employee(employee_id="EMP-C", name="No Rate", hourly_cost=None),
            ]
        )
        db.commit()

    csv_payload = (
        "employee_id,task_name,duration_minutes,tool_name,timestamp,outcome\n"
        "EMP-A,Zero Duration Check,0,CLI,2026-12-01T08:00:00,completed\n"
        "EMP-A,Mixed Rate Task,30,Portal,2026-12-01T09:00:00,completed\n"
        "EMP-B,Mixed Rate Task,30,Portal,2026-12-01T10:00:00,completed\n"
        "EMP-C,Unpriced Task,45,Email,2026-12-01T11:00:00,completed\n"
    ).encode("utf-8")

    upload = test_client.post(
        "/api/activities/upload",
        files={"file": ("rates.csv", csv_payload, "text/csv")},
    )
    assert upload.status_code == 200
    assert upload.json()["rows_inserted"] == 4

    by_task = {
        w["task_name"]: w for w in test_client.get("/api/analytics/workflows").json()["workflows"]
    }

    assert by_task["Zero Duration Check"]["total_minutes"] == 0.0
    assert by_task["Zero Duration Check"]["estimated_labor_cost"] == 0.0
    assert by_task["Zero Duration Check"]["cost_status"] == "available"

    # 0.5h * $40 + 0.5h * $80 = $60.00
    assert by_task["Mixed Rate Task"]["estimated_labor_cost"] == 60.0
    assert by_task["Mixed Rate Task"]["cost_status"] == "available"

    # Missing hourly rate must be unavailable, never invented
    assert by_task["Unpriced Task"]["estimated_labor_cost"] is None
    assert by_task["Unpriced Task"]["cost_status"] == "unavailable"
    assert "unavailable" in by_task["Unpriced Task"]["cost_label"].lower()


def test_date_range_filtering(client):
    test_client, SessionCls = client
    with SessionCls() as db:
        load_sample_datasets(db, reset=True)

    full = test_client.get("/api/analytics/overview").json()
    filtered = test_client.get(
        "/api/analytics/overview",
        params={"start_date": "2026-11-25T00:00:00", "end_date": "2026-12-05T23:59:59"},
    ).json()

    assert 0 < filtered["total_activities"] < full["total_activities"]
    assert filtered["total_hours"] < full["total_hours"]

