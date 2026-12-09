"""LangGraph workflow intelligence agent using MCP analytics tools."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.mcp.client import MCPToolClient
from backend.services.llm_client import LLMClient


class WorkflowAgentState(TypedDict, total=False):
    """State passed through the Workflow Intelligence LangGraph pipeline."""

    start_date: str | None
    end_date: str | None
    top_n: int
    raw_workflows: list[dict[str, Any]]
    repetitive_tasks: list[dict[str, Any]]
    costed_tasks: list[dict[str, Any]]
    ranked_opportunities: list[dict[str, Any]]
    summary: str
    recommendations: list[dict[str, Any]]
    used_fallback: bool
    tool_trace: list[str]


class WorkflowIntelligenceAgent:
    """Orchestrates workflow analysis, cost checks, and structured recommendations."""

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.llm_client = llm_client or LLMClient()
        self.mcp = MCPToolClient(session_factory=session_factory, llm_client=self.llm_client)
        self.graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(WorkflowAgentState)
        graph.add_node("load_workflow_metrics", self._load_workflow_metrics)
        graph.add_node("identify_repetitive_tasks", self._identify_repetitive_tasks)
        graph.add_node("estimate_time_and_labor_cost", self._estimate_time_and_labor_cost)
        graph.add_node("rank_automation_opportunities", self._rank_automation_opportunities)
        graph.add_node("generate_recommendation", self._generate_recommendation)

        graph.add_edge(START, "load_workflow_metrics")
        graph.add_edge("load_workflow_metrics", "identify_repetitive_tasks")
        graph.add_edge("identify_repetitive_tasks", "estimate_time_and_labor_cost")
        graph.add_edge("estimate_time_and_labor_cost", "rank_automation_opportunities")
        graph.add_edge("rank_automation_opportunities", "generate_recommendation")
        graph.add_edge("generate_recommendation", END)
        return graph.compile()

    def _load_workflow_metrics(self, state: WorkflowAgentState) -> WorkflowAgentState:
        trace = list(state.get("tool_trace", []))
        args: dict[str, Any] = {}
        if state.get("start_date"):
            args["start_date"] = state["start_date"]
        if state.get("end_date"):
            args["end_date"] = state["end_date"]

        analytics = self.mcp.call_tool("analyze_workflow", args)
        trace.append("mcp:analyze_workflow")
        return {
            "raw_workflows": analytics.get("workflows", []),
            "tool_trace": trace,
        }

    def _identify_repetitive_tasks(self, state: WorkflowAgentState) -> WorkflowAgentState:
        workflows = state.get("raw_workflows", [])
        # Keep tasks with at least 2 occurrences when available; otherwise fall back to all tasks.
        repeated = [w for w in workflows if int(w.get("frequency", 0)) >= 2]
        return {"repetitive_tasks": repeated or workflows}

    def _estimate_time_and_labor_cost(self, state: WorkflowAgentState) -> WorkflowAgentState:
        trace = list(state.get("tool_trace", []))
        top_n = int(state.get("top_n", 3))
        candidates = state.get("repetitive_tasks", [])[:top_n]
        enriched: list[dict[str, Any]] = []

        for wf in candidates:
            cost_info = self.mcp.call_tool("calculate_task_cost", {"task_name": wf["task_name"]})
            trace.append(f"mcp:calculate_task_cost({wf['task_name']})")
            merged = dict(wf)
            merged.update(cost_info)
            enriched.append(merged)

        return {"costed_tasks": enriched, "tool_trace": trace}

    def _rank_automation_opportunities(self, state: WorkflowAgentState) -> WorkflowAgentState:
        tasks = list(state.get("costed_tasks", []))
        tasks.sort(
            key=lambda item: (
                float(item.get("opportunity_score", 0.0)),
                float(item.get("total_minutes", 0.0)),
            ),
            reverse=True,
        )
        return {"ranked_opportunities": tasks}

    def _generate_recommendation(self, state: WorkflowAgentState) -> WorkflowAgentState:
        top_n = int(state.get("top_n", 3))
        ranked = state.get("ranked_opportunities", [])
        output = self.llm_client.recommend_workflows(ranked, top_n=top_n)
        return {
            "summary": output.summary,
            "recommendations": [r.model_dump(mode="json") for r in output.recommendations],
            "used_fallback": output.used_fallback,
        }

    def run(
        self,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        top_n: int = 3,
    ) -> dict[str, Any]:
        """Execute the LangGraph workflow intelligence pipeline."""
        initial: WorkflowAgentState = {
            "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat() if end_date else None,
            "top_n": top_n,
            "tool_trace": [],
        }
        result = self.graph.invoke(initial)
        return {
            "summary": result.get("summary", ""),
            "recommendations": result.get("recommendations", []),
            "used_fallback": bool(result.get("used_fallback", True)),
            "tool_trace": result.get("tool_trace", []),
        }

