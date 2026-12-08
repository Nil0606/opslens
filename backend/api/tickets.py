"""FastAPI routes for support tickets and automation audit logs."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import AutomationLog, SupportTicket
from backend.schemas import AutomationLogResponse, SupportTicketResponse

router = APIRouter(tags=["tickets"])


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


@router.get("/api/tickets/{ticket_id}", response_model=SupportTicketResponse)
def get_ticket(ticket_id: str, db: Session = Depends(get_db)) -> SupportTicketResponse:
    """Fetch a single support ticket by ID."""
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail=f"Ticket '{ticket_id}' not found.")
    return SupportTicketResponse.model_validate(ticket)


@router.get("/api/logs", response_model=list[AutomationLogResponse])
def list_automation_logs(db: Session = Depends(get_db)) -> list[AutomationLogResponse]:
    """List recorded automation proposals, approvals, rejections, and executions."""
    rows = db.scalars(select(AutomationLog).order_by(AutomationLog.id.desc())).all()
    return [AutomationLogResponse.model_validate(row) for row in rows]

