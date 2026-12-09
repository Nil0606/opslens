"""FastAPI routes for support tickets, classification proposals, approvals, and logs."""

from fastapi import APIRouter, Depends, HTTPException, Query
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.agents import SupportAutomationAgent
from backend.database import get_db
from backend.mcp import MCPToolClient, MCPToolExecutionError
from backend.models import AutomationLog, SupportTicket
from backend.schemas import (
    AutomationLogResponse,
    AutomationMetricsResponse,
    SupportTicketCreateRequest,
    SupportTicketResponse,
    TicketApprovalRequest,
    TicketApprovalResponse,
    TicketProposalResponse,
)
from backend.services.tickets import create_support_ticket

router = APIRouter(tags=["tickets"])

_SUPPORT_CHECKPOINTER = MemorySaver()


def _session_factory_from_db(db: Session) -> sessionmaker[Session]:
    return sessionmaker(
        bind=db.get_bind(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@router.get("/api/tickets", response_model=list[SupportTicketResponse])
def list_tickets(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[SupportTicketResponse]:
    """List support tickets from the local support simulator."""
    stmt = select(SupportTicket).order_by(SupportTicket.ticket_id)
    if status:
        stmt = stmt.where(SupportTicket.status == status)
    rows = db.scalars(stmt).all()
    return [SupportTicketResponse.model_validate(row) for row in rows]


@router.post("/api/tickets", response_model=SupportTicketResponse, status_code=201)
def create_ticket(
    body: SupportTicketCreateRequest,
    db: Session = Depends(get_db),
) -> SupportTicketResponse:
    """Submit a new support ticket into the local simulator."""
    try:
        ticket = create_support_ticket(
            db=db,
            ticket_id=body.ticket_id,
            description=body.description,
            category=body.category,
            priority=body.priority,
            assigned_team=body.assigned_team,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SupportTicketResponse.model_validate(ticket)


@router.get("/api/tickets/{ticket_id}", response_model=SupportTicketResponse)
def get_ticket(ticket_id: str, db: Session = Depends(get_db)) -> SupportTicketResponse:
    """Fetch a single support ticket by ID."""
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail=f"Ticket '{ticket_id}' not found.")
    return SupportTicketResponse.model_validate(ticket)


@router.post("/api/tickets/{ticket_id}/propose", response_model=TicketProposalResponse)
def propose_ticket_routing(
    ticket_id: str,
    db: Session = Depends(get_db),
) -> TicketProposalResponse:
    """Classify a ticket via LangGraph + MCP and pause for human approval."""
    if db.get(SupportTicket, ticket_id) is None:
        raise HTTPException(status_code=404, detail=f"Ticket '{ticket_id}' not found.")

    agent = SupportAutomationAgent(
        session_factory=_session_factory_from_db(db),
        checkpointer=_SUPPORT_CHECKPOINTER,
    )
    try:
        result = agent.propose(ticket_id)
    except MCPToolExecutionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return TicketProposalResponse(**result)


@router.post("/api/tickets/{ticket_id}/approve", response_model=TicketApprovalResponse)
def approve_or_decline_ticket_routing(
    ticket_id: str,
    body: TicketApprovalRequest,
    db: Session = Depends(get_db),
) -> TicketApprovalResponse:
    """Approve or decline a proposed ticket routing; assignment executes only if approved=True."""
    if db.get(SupportTicket, ticket_id) is None:
        raise HTTPException(status_code=404, detail=f"Ticket '{ticket_id}' not found.")

    agent = SupportAutomationAgent(
        session_factory=_session_factory_from_db(db),
        checkpointer=_SUPPORT_CHECKPOINTER,
    )
    try:
        result = agent.decide(
            ticket_id=ticket_id,
            category=body.category,
            priority=body.priority,
            assigned_team=body.assigned_team,
            approved=body.approved,
            rationale=body.rationale,
            thread_id=body.thread_id,
        )
    except (ValueError, MCPToolExecutionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return TicketApprovalResponse(**result)


@router.get("/api/logs", response_model=list[AutomationLogResponse])
def list_automation_logs(db: Session = Depends(get_db)) -> list[AutomationLogResponse]:
    """List recorded automation proposals, approvals, rejections, and executions."""
    rows = db.scalars(select(AutomationLog).order_by(AutomationLog.id.desc())).all()
    return [AutomationLogResponse.model_validate(row) for row in rows]


@router.get("/api/automation/metrics", response_model=AutomationMetricsResponse)
async def get_automation_metrics_endpoint(
    db: Session = Depends(get_db),
) -> AutomationMetricsResponse:
    """Return execution counts and ticket metrics via the OpsLens MCP tool."""
    client = MCPToolClient(session_factory=_session_factory_from_db(db))
    metrics = await client.acall_tool("get_automation_metrics", {})
    return AutomationMetricsResponse(**metrics)
