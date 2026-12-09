"""Pydantic schemas for LangGraph agents, recommendations, MCP tools, and approvals."""

from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field

from backend.schemas.tickets import (
    AutomationLogResponse,
    AutomationMetricsResponse,
    SupportTicketResponse,
)
from backend.services.llm_client import WorkflowRecommendationItem


class WorkflowRecommendationsRequest(BaseModel):
    """Request to run the LangGraph workflow intelligence recommendation agent."""

    start_date: datetime | None = None
    end_date: datetime | None = None
    top_n: int = Field(default=3, ge=1, le=10)


class WorkflowRecommendationsResponse(BaseModel):
    """Structured recommendations returned by the workflow intelligence agent."""

    summary: str
    recommendations: list[WorkflowRecommendationItem]
    used_fallback: bool
    tool_trace: list[str] = Field(default_factory=list)


class RecommendationDecisionRequest(BaseModel):
    """Human approval or rejection of a proposed workflow automation."""

    task_name: str = Field(min_length=1)
    recommended_automation: str = Field(min_length=1)
    approved: bool
    reviewer_note: str | None = None


class TicketProposalResponse(BaseModel):
    """Result of running the support agent up to the human approval gate."""

    ticket: SupportTicketResponse
    proposed_category: str
    proposed_priority: str
    proposed_team: str
    confidence: float
    rationale: str
    ambiguous: bool
    used_fallback: bool
    awaiting_approval: bool = True
    thread_id: str
    tool_trace: list[str] = Field(default_factory=list)
    proposal_log: AutomationLogResponse


class TicketApprovalRequest(BaseModel):
    """Explicit human approval or rejection for a proposed ticket assignment."""

    category: str = Field(min_length=1)
    priority: str = Field(min_length=1)
    assigned_team: str = Field(min_length=1)
    approved: bool
    rationale: str | None = None
    thread_id: str | None = None


class TicketApprovalResponse(BaseModel):
    """Result after human decision on ticket assignment."""

    approved: bool
    ticket: SupportTicketResponse
    automation_log: AutomationLogResponse
    metrics: AutomationMetricsResponse
    tool_trace: list[str] = Field(default_factory=list)


class MCPToolInfo(BaseModel):
    """Metadata for a discoverable MCP tool."""

    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=dict)

