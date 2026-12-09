"""OpsLens MCP server exposing workflow analytics and support automation tools."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from mcp.server.mcpserver import MCPServer
from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.services.analytics import compute_workflow_analytics
from backend.services.llm_client import LLMClient
from backend.services.tickets import (
    assign_ticket_with_approval,
    compute_automation_metrics,
    get_ticket_by_id,
)


def _parse_optional_dt(value: str | None) -> datetime | None:
    if value is None or not str(value).strip():
        return None
    return datetime.fromisoformat(str(value).strip())


def create_opslens_mcp_server(
    session_factory: Callable[[], Session] = SessionLocal,
    llm_client: LLMClient | None = None,
) -> MCPServer:
    """Create an MCPServer instance wired to the provided DB session factory."""
    server = MCPServer("OpsLens")
    client = llm_client or LLMClient()

    @server.tool()
    def analyze_workflow(
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        """Return task frequency, time aggregates, labor costs, and ranked opportunity scores."""
        start_dt = _parse_optional_dt(start_date)
        end_dt = _parse_optional_dt(end_date)
        with session_factory() as db:
            result = compute_workflow_analytics(db, start_date=start_dt, end_date=end_dt)
            return result.model_dump(mode="json")

    @server.tool()
    def calculate_task_cost(task_name: str) -> dict[str, Any]:
        """Calculate estimated labor cost for a specific task using available hourly rates."""
        clean_name = task_name.strip()
        if not clean_name:
            raise ValueError("task_name cannot be empty.")
        with session_factory() as db:
            result = compute_workflow_analytics(db, task_name=clean_name)
            if not result.workflows:
                raise ValueError(f"No activity records found for task '{clean_name}'.")
            wf = result.workflows[0]
            return {
                "task_name": wf.task_name,
                "frequency": wf.frequency,
                "total_minutes": wf.total_minutes,
                "total_hours": wf.total_hours,
                "estimated_labor_cost": wf.estimated_labor_cost,
                "cost_status": wf.cost_status,
                "cost_label": wf.cost_label,
                "missing_rate_records": wf.missing_rate_records,
            }

    @server.tool()
    def get_support_ticket(ticket_id: str) -> dict[str, Any]:
        """Fetch a support ticket by ID from the local simulator database."""
        clean_id = ticket_id.strip()
        if not clean_id:
            raise ValueError("ticket_id cannot be empty.")
        with session_factory() as db:
            ticket = get_ticket_by_id(db, clean_id)
            return {
                "ticket_id": ticket.ticket_id,
                "description": ticket.description,
                "category": ticket.category,
                "priority": ticket.priority,
                "assigned_team": ticket.assigned_team,
                "status": ticket.status,
                "created_at": ticket.created_at.isoformat(),
            }

    @server.tool()
    def classify_support_ticket(
        ticket_id: str,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Return category, priority, suggested team, and rationale without mutating the ticket."""
        clean_id = ticket_id.strip()
        if not clean_id:
            raise ValueError("ticket_id cannot be empty.")
        with session_factory() as db:
            ticket = get_ticket_by_id(db, clean_id)
            text = description if description is not None else ticket.description
        classification = client.classify_ticket(clean_id, text)
        return {
            "ticket_id": clean_id,
            **classification.model_dump(mode="json"),
        }

    @server.tool()
    def assign_support_ticket(
        ticket_id: str,
        category: str,
        priority: str,
        assigned_team: str,
        approved: bool = False,
        rationale: str | None = None,
    ) -> dict[str, Any]:
        """Update the assigned team for a ticket ONLY after explicit human approval."""
        if approved is not True:
            raise ValueError(
                "Tool safety rule violation: assign_support_ticket requires approved=True."
            )
        clean_id = ticket_id.strip()
        if not clean_id:
            raise ValueError("ticket_id cannot be empty.")
        with session_factory() as db:
            ticket, log = assign_ticket_with_approval(
                db=db,
                ticket_id=clean_id,
                category=category,
                priority=priority,
                assigned_team=assigned_team,
                approved=True,
                rationale=rationale,
            )
            return {
                "ticket": {
                    "ticket_id": ticket.ticket_id,
                    "description": ticket.description,
                    "category": ticket.category,
                    "priority": ticket.priority,
                    "assigned_team": ticket.assigned_team,
                    "status": ticket.status,
                    "created_at": ticket.created_at.isoformat(),
                },
                "automation_log": {
                    "id": log.id,
                    "ticket_id": log.ticket_id,
                    "action": log.action,
                    "status": log.status,
                    "result": log.result,
                    "created_at": log.created_at.isoformat(),
                },
            }

    @server.tool()
    def get_automation_metrics() -> dict[str, Any]:
        """Return ticket counts and recorded automation execution outcomes."""
        with session_factory() as db:
            return compute_automation_metrics(db)

    return server


mcp_server = create_opslens_mcp_server()

if __name__ == "__main__":
    mcp_server.run()

