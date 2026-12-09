"""Pydantic schemas for support tickets and automation logs."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class SupportTicketCreateRequest(BaseModel):
    """Request body to submit a new support ticket into the local simulator."""

    ticket_id: str | None = None
    description: str = Field(min_length=1)
    category: str | None = None
    priority: str | None = None
    assigned_team: str | None = None


class SupportTicketResponse(BaseModel):
    """Support ticket representation."""

    model_config = ConfigDict(from_attributes=True)

    ticket_id: str
    description: str
    category: str | None = None
    priority: str | None = None
    assigned_team: str | None = None
    status: str
    created_at: datetime


class AutomationLogResponse(BaseModel):
    """Audit log entry for proposed or executed automations."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: str | None = None
    action: str
    status: str
    result: str
    created_at: datetime


class AutomationMetricsResponse(BaseModel):
    """Aggregated ticket and automation execution metrics."""

    total_tickets: int
    open_tickets: int
    assigned_tickets: int
    resolved_tickets: int
    total_automation_logs: int
    executed_count: int
    declined_count: int
    proposed_count: int
    approved_recommendations_count: int
