"""FastAPI routes for LangGraph workflow recommendations and MCP tool discovery."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, sessionmaker

from backend.agents import WorkflowIntelligenceAgent
from backend.database import get_db
from backend.mcp import MCPToolClient, MCPToolExecutionError
from backend.schemas import (
    AutomationLogResponse,
    MCPToolInfo,
    RecommendationDecisionRequest,
    WorkflowRecommendationsRequest,
    WorkflowRecommendationsResponse,
)
from backend.services.tickets import record_automation_log

router = APIRouter(tags=["agents"])


def _session_factory_from_db(db: Session) -> sessionmaker[Session]:
    return sessionmaker(
        bind=db.get_bind(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@router.get("/api/mcp/tools", response_model=list[MCPToolInfo])
async def discover_mcp_tools(db: Session = Depends(get_db)) -> list[MCPToolInfo]:
    """Discover all callable tools exposed by the OpsLens MCP server."""
    client = MCPToolClient(session_factory=_session_factory_from_db(db))
    tools = await client.alist_tools()
    return [MCPToolInfo(**tool) for tool in tools]


@router.post("/api/agents/recommendations", response_model=WorkflowRecommendationsResponse)
def run_workflow_recommendations(
    body: WorkflowRecommendationsRequest | None = None,
    db: Session = Depends(get_db),
) -> WorkflowRecommendationsResponse:
    """Run the LangGraph workflow intelligence agent to generate ranked automation proposals."""
    req = body or WorkflowRecommendationsRequest()
    agent = WorkflowIntelligenceAgent(session_factory=_session_factory_from_db(db))
    try:
        result = agent.run(
            start_date=req.start_date,
            end_date=req.end_date,
            top_n=req.top_n,
        )
    except MCPToolExecutionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return WorkflowRecommendationsResponse(**result)


@router.post("/api/agents/recommendations/decision", response_model=AutomationLogResponse)
def record_recommendation_decision(
    body: RecommendationDecisionRequest,
    db: Session = Depends(get_db),
) -> AutomationLogResponse:
    """Record human approval or rejection of a workflow automation recommendation."""
    status = "approved" if body.approved else "declined"
    note = f" Note: {body.reviewer_note.strip()}" if body.reviewer_note and body.reviewer_note.strip() else ""
    entry = record_automation_log(
        db=db,
        action=f"workflow_recommendation:{body.task_name}",
        status=status,
        result=f"Reviewer {status} automation proposal '{body.recommended_automation}'.{note}",
    )
    return AutomationLogResponse.model_validate(entry)

