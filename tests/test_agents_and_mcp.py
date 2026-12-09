"""Tests for provider-neutral LLM client, MCP tools, LangGraph agents, and ticket approval flow."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.agents import SupportAutomationAgent, WorkflowIntelligenceAgent
from backend.database import create_db_engine, get_db, init_db, load_sample_datasets
from backend.main import app
from backend.mcp import MCPToolClient, MCPToolExecutionError
from backend.services.llm_client import LLMClient


@pytest.fixture()
def client(tmp_path: Path):
    """Create an isolated TestClient and session factory backed by temporary SQLite."""
    db_path = tmp_path / "test_phase2.db"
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


def test_mcp_tool_discovery_and_safety_rule(client):
    test_client, SessionCls = client
    with SessionCls() as db:
        load_sample_datasets(db, reset=True)

    resp = test_client.get("/api/mcp/tools")
    assert resp.status_code == 200
    tool_names = {t["name"] for t in resp.json()}
    assert tool_names == {
        "analyze_workflow",
        "calculate_task_cost",
        "get_support_ticket",
        "classify_support_ticket",
        "assign_support_ticket",
        "get_automation_metrics",
    }

    mcp_client = MCPToolClient(session_factory=SessionCls)
    # Tool safety rule: calling assign_support_ticket without approved=True must fail
    with pytest.raises(MCPToolExecutionError):
        mcp_client.call_tool(
            "assign_support_ticket",
            {
                "ticket_id": "TKT-1001",
                "category": "Account access",
                "priority": "high",
                "assigned_team": "Account Support",
                "approved": False,
            },
        )

    # Ticket remains unchanged in DB
    ticket_after = test_client.get("/api/tickets/TKT-1001").json()
    assert ticket_after["status"] == "open"
    assert ticket_after["assigned_team"] is None

    # Unknown tool raises MCPToolExecutionError
    with pytest.raises(MCPToolExecutionError):
        mcp_client.call_tool("nonexistent_tool", {})


def test_workflow_intelligence_agent_and_recommendation_decision(client):
    test_client, SessionCls = client
    with SessionCls() as db:
        load_sample_datasets(db, reset=True)

    rec_resp = test_client.post("/api/agents/recommendations", json={"top_n": 3})
    assert rec_resp.status_code == 200
    data = rec_resp.json()
    assert len(data["recommendations"]) == 3
    assert data["recommendations"][0]["task_name"] == "Support Ticket Triage & Routing"
    assert "mcp:analyze_workflow" in data["tool_trace"]
    assert any(t.startswith("mcp:calculate_task_cost") for t in data["tool_trace"])
    assert "estimates" in data["summary"].lower()

    # Approve recommendation decision and confirm log persistence
    decision_resp = test_client.post(
        "/api/agents/recommendations/decision",
        json={
            "task_name": "Support Ticket Triage & Routing",
            "recommended_automation": data["recommendations"][0]["recommended_automation"],
            "approved": True,
            "reviewer_note": "Proceed with support ticket pilot.",
        },
    )
    assert decision_resp.status_code == 200
    assert decision_resp.json()["status"] == "approved"

    logs = test_client.get("/api/logs").json()
    assert any(l["action"] == "workflow_recommendation:Support Ticket Triage & Routing" for l in logs)


def test_support_ticket_propose_approve_and_persistence(client):
    test_client, SessionCls = client
    with SessionCls() as db:
        load_sample_datasets(db, reset=True)

    # 1. Propose classification & routing (pauses before human approval gate)
    prop_resp = test_client.post("/api/tickets/TKT-1002/propose")
    assert prop_resp.status_code == 200
    proposal = prop_resp.json()
    assert proposal["proposed_category"] == "Billing"
    assert proposal["proposed_team"] == "Billing Support"
    assert proposal["awaiting_approval"] is True
    assert "mcp:get_support_ticket(TKT-1002)" in proposal["tool_trace"]
    assert "mcp:classify_support_ticket(TKT-1002)" in proposal["tool_trace"]

    # Ticket must NOT be assigned yet before human approval
    ticket_before = test_client.get("/api/tickets/TKT-1002").json()
    assert ticket_before["status"] == "open"
    assert ticket_before["assigned_team"] is None

    # 2. Approve via human decision endpoint -> invokes MCP assign_support_ticket
    approve_resp = test_client.post(
        "/api/tickets/TKT-1002/approve",
        json={
            "category": proposal["proposed_category"],
            "priority": proposal["proposed_priority"],
            "assigned_team": proposal["proposed_team"],
            "approved": True,
            "rationale": proposal["rationale"],
            "thread_id": proposal["thread_id"],
        },
    )
    assert approve_resp.status_code == 200
    approved_payload = approve_resp.json()
    assert approved_payload["approved"] is True
    assert approved_payload["ticket"]["status"] == "assigned"
    assert approved_payload["ticket"]["category"] == "Billing"
    assert approved_payload["ticket"]["assigned_team"] == "Billing Support"
    assert approved_payload["automation_log"]["status"] == "executed"
    assert "mcp:assign_support_ticket(TKT-1002)" in approved_payload["tool_trace"]
    assert approved_payload["metrics"]["executed_count"] >= 1

    # Confirm persisted state matches
    persisted = test_client.get("/api/tickets/TKT-1002").json()
    assert persisted["status"] == "assigned"
    assert persisted["assigned_team"] == "Billing Support"


def test_support_declined_approval_invalid_category_and_new_ticket(client):
    test_client, SessionCls = client
    with SessionCls() as db:
        load_sample_datasets(db, reset=True)

    # Create a fresh ticket via API
    create_resp = test_client.post(
        "/api/tickets",
        json={"description": "Cannot log in after password reset; Okta MFA rejects code."},
    )
    assert create_resp.status_code == 201
    new_id = create_resp.json()["ticket_id"]

    # Propose twice (repeated invocation check)
    p1 = test_client.post(f"/api/tickets/{new_id}/propose").json()
    p2 = test_client.post(f"/api/tickets/{new_id}/propose").json()
    assert p1["thread_id"] != p2["thread_id"]
    assert p2["proposed_category"] == "Account access"

    # Invalid category on approval must fail 400 and not mutate ticket
    bad_cat = test_client.post(
        f"/api/tickets/{new_id}/approve",
        json={
            "category": "InvalidCategory",
            "priority": "high",
            "assigned_team": "Account Support",
            "approved": True,
            "thread_id": p2["thread_id"],
        },
    )
    assert bad_cat.status_code == 400

    # Declined approval keeps ticket unchanged and logs 'declined'
    decline_resp = test_client.post(
        f"/api/tickets/{new_id}/approve",
        json={
            "category": p1["proposed_category"],
            "priority": p1["proposed_priority"],
            "assigned_team": p1["proposed_team"],
            "approved": False,
            "thread_id": p1["thread_id"],
        },
    )
    assert decline_resp.status_code == 200
    declined = decline_resp.json()
    assert declined["approved"] is False
    assert declined["ticket"]["status"] == "open"
    assert declined["ticket"]["assigned_team"] is None
    assert declined["automation_log"]["status"] == "declined"
    assert declined["metrics"]["declined_count"] >= 1


def test_llm_malformed_output_missing_context_and_ambiguous_ticket(client):
    test_client, SessionCls = client

    # Malformed LLM output gracefully falls back without crashing
    llm = LLMClient(provider="openai", api_key="test-key", model="gpt-4o-mini")
    llm._call_provider_text = lambda _sys, _usr: "{not valid json"
    res = llm.classify_ticket("TKT-X", "Customer overcharged on monthly invoice.")
    assert res.category == "Billing"
    assert res.used_fallback is True
    assert "fallback" in res.rationale.lower()

    # Ambiguous / vague ticket flags ambiguous=True
    ambiguous = llm.classify_ticket("TKT-AMB", "Something seems off since Tuesday, please check.")
    assert ambiguous.ambiguous is True
    assert ambiguous.confidence <= 0.5

    # Missing context: WorkflowIntelligenceAgent with empty DB returns empty recommendations cleanly
    wf_agent = WorkflowIntelligenceAgent(session_factory=SessionCls, llm_client=LLMClient(provider="mock"))
    empty_recs = wf_agent.run(top_n=3)
    assert empty_recs["recommendations"] == []

    # Tool failure: proposing on missing ticket returns 404 from API and MCPToolExecutionError from agent
    missing_resp = test_client.post("/api/tickets/TKT-DOES-NOT-EXIST/propose")
    assert missing_resp.status_code == 404

    sup_agent = SupportAutomationAgent(session_factory=SessionCls)
    with pytest.raises(MCPToolExecutionError):
        sup_agent.propose("TKT-DOES-NOT-EXIST")

