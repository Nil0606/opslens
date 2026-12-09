"""LangGraph support ticket automation agent with human-in-the-loop approval."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal, TypedDict
from uuid import uuid4

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.mcp.client import MCPToolClient
from backend.services.llm_client import LLMClient
from backend.services.tickets import assign_ticket_with_approval, record_automation_log


class SupportAgentState(TypedDict, total=False):
    """State passed through the Support Ticket Automation LangGraph workflow."""

    ticket_id: str
    ticket: dict[str, Any]
    proposed_category: str
    proposed_priority: str
    proposed_team: str
    confidence: float
    rationale: str
    ambiguous: bool
    used_fallback: bool
    approved: bool | None
    final_category: str
    final_priority: str
    final_team: str
    final_rationale: str | None
    updated_ticket: dict[str, Any]
    automation_log: dict[str, Any]
    metrics: dict[str, Any]
    tool_trace: list[str]


class SupportAutomationAgent:
    """Coordinates ticket classification, human approval gate, and MCP assignment."""

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        llm_client: LLMClient | None = None,
        checkpointer: MemorySaver | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.llm_client = llm_client or LLMClient()
        self.mcp = MCPToolClient(session_factory=session_factory, llm_client=self.llm_client)
        self.checkpointer = checkpointer or MemorySaver()
        self.graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(SupportAgentState)
        graph.add_node("read_ticket", self._read_ticket)
        graph.add_node("classify_ticket", self._classify_ticket)
        graph.add_node("propose_routing", self._propose_routing)
        graph.add_node("human_approval_gate", self._human_approval_gate)
        graph.add_node("execute_assignment", self._execute_assignment)
        graph.add_node("record_declined", self._record_declined)
        graph.add_node("collect_metrics", self._collect_metrics)

        graph.add_edge(START, "read_ticket")
        graph.add_edge("read_ticket", "classify_ticket")
        graph.add_edge("classify_ticket", "propose_routing")
        graph.add_edge("propose_routing", "human_approval_gate")
        graph.add_conditional_edges(
            "human_approval_gate",
            self._route_after_approval,
            {
                "execute": "execute_assignment",
                "decline": "record_declined",
            },
        )
        graph.add_edge("execute_assignment", "collect_metrics")
        graph.add_edge("record_declined", "collect_metrics")
        graph.add_edge("collect_metrics", END)
        return graph.compile(checkpointer=self.checkpointer)

    def _read_ticket(self, state: SupportAgentState) -> SupportAgentState:
        trace = list(state.get("tool_trace", []))
        ticket_id = state["ticket_id"]
        ticket = self.mcp.call_tool("get_support_ticket", {"ticket_id": ticket_id})
        trace.append(f"mcp:get_support_ticket({ticket_id})")
        return {"ticket": ticket, "tool_trace": trace}

    def _classify_ticket(self, state: SupportAgentState) -> SupportAgentState:
        trace = list(state.get("tool_trace", []))
        ticket = state["ticket"]
        classification = self.mcp.call_tool(
            "classify_support_ticket",
            {
                "ticket_id": ticket["ticket_id"],
                "description": ticket["description"],
            },
        )
        trace.append(f"mcp:classify_support_ticket({ticket['ticket_id']})")
        return {
            "proposed_category": classification["category"],
            "proposed_priority": classification["priority"],
            "proposed_team": classification["suggested_team"],
            "confidence": float(classification["confidence"]),
            "rationale": classification["rationale"],
            "ambiguous": bool(classification.get("ambiguous", False)),
            "used_fallback": bool(classification.get("used_fallback", True)),
            "tool_trace": trace,
        }

    def _propose_routing(self, state: SupportAgentState) -> SupportAgentState:
        ticket_id = state["ticket_id"]
        with self.session_factory() as db:
            log = record_automation_log(
                db=db,
                ticket_id=ticket_id,
                action="ticket_classification_proposal",
                status="proposed",
                result=(
                    f"Proposed category='{state['proposed_category']}', "
                    f"priority='{state['proposed_priority']}', "
                    f"team='{state['proposed_team']}' "
                    f"(confidence={state['confidence']:.2f}). "
                    f"Rationale: {state['rationale']}"
                ),
            )
            log_dict = {
                "id": log.id,
                "ticket_id": log.ticket_id,
                "action": log.action,
                "status": log.status,
                "result": log.result,
                "created_at": log.created_at.isoformat(),
            }
        return {"automation_log": log_dict}

    def _human_approval_gate(self, state: SupportAgentState) -> SupportAgentState:
        decision = interrupt(
            {
                "ticket_id": state["ticket_id"],
                "proposed_category": state["proposed_category"],
                "proposed_priority": state["proposed_priority"],
                "proposed_team": state["proposed_team"],
                "rationale": state["rationale"],
            }
        )
        return {
            "approved": bool(decision.get("approved", False)),
            "final_category": str(decision.get("category") or state["proposed_category"]),
            "final_priority": str(decision.get("priority") or state["proposed_priority"]),
            "final_team": str(decision.get("assigned_team") or state["proposed_team"]),
            "final_rationale": decision.get("rationale") or state.get("rationale"),
        }

    def _route_after_approval(self, state: SupportAgentState) -> Literal["execute", "decline"]:
        return "execute" if state.get("approved") is True else "decline"

    def _execute_assignment(self, state: SupportAgentState) -> SupportAgentState:
        trace = list(state.get("tool_trace", []))
        ticket_id = state["ticket_id"]
        result = self.mcp.call_tool(
            "assign_support_ticket",
            {
                "ticket_id": ticket_id,
                "category": state["final_category"],
                "priority": state["final_priority"],
                "assigned_team": state["final_team"],
                "approved": True,
                "rationale": state.get("final_rationale"),
            },
        )
        trace.append(f"mcp:assign_support_ticket({ticket_id})")
        return {
            "updated_ticket": result["ticket"],
            "automation_log": result["automation_log"],
            "tool_trace": trace,
        }

    def _record_declined(self, state: SupportAgentState) -> SupportAgentState:
        with self.session_factory() as db:
            ticket, log = assign_ticket_with_approval(
                db=db,
                ticket_id=state["ticket_id"],
                category=state["final_category"],
                priority=state["final_priority"],
                assigned_team=state["final_team"],
                approved=False,
                rationale=state.get("final_rationale"),
            )
            return {
                "updated_ticket": {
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

    def _collect_metrics(self, state: SupportAgentState) -> SupportAgentState:
        trace = list(state.get("tool_trace", []))
        metrics = self.mcp.call_tool("get_automation_metrics", {})
        trace.append("mcp:get_automation_metrics")
        return {"metrics": metrics, "tool_trace": trace}

    def propose(self, ticket_id: str) -> dict[str, Any]:
        """Run ticket classification and pause before the human approval gate."""
        thread_id = f"{ticket_id}-{uuid4().hex[:8]}"
        config = {"configurable": {"thread_id": thread_id}}
        state = self.graph.invoke(
            {"ticket_id": ticket_id, "tool_trace": []},
            config=config,
        )
        return {
            "ticket": state["ticket"],
            "proposed_category": state["proposed_category"],
            "proposed_priority": state["proposed_priority"],
            "proposed_team": state["proposed_team"],
            "confidence": state["confidence"],
            "rationale": state["rationale"],
            "ambiguous": state["ambiguous"],
            "used_fallback": state["used_fallback"],
            "awaiting_approval": True,
            "thread_id": thread_id,
            "tool_trace": state.get("tool_trace", []),
            "proposal_log": state["automation_log"],
        }

    def decide(
        self,
        ticket_id: str,
        category: str,
        priority: str,
        assigned_team: str,
        approved: bool,
        rationale: str | None = None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        """Resume a paused LangGraph thread with human approval, or apply safe decision directly."""
        if thread_id:
            config = {"configurable": {"thread_id": thread_id}}
            snapshot = self.graph.get_state(config)
            if snapshot and snapshot.next:
                resumed = self.graph.invoke(
                    Command(
                        resume={
                            "approved": approved,
                            "category": category,
                            "priority": priority,
                            "assigned_team": assigned_team,
                            "rationale": rationale,
                        }
                    ),
                    config=config,
                )
                return {
                    "approved": approved,
                    "ticket": resumed["updated_ticket"],
                    "automation_log": resumed["automation_log"],
                    "metrics": resumed["metrics"],
                    "tool_trace": resumed.get("tool_trace", []),
                }

        trace: list[str] = []
        if approved:
            result = self.mcp.call_tool(
                "assign_support_ticket",
                {
                    "ticket_id": ticket_id,
                    "category": category,
                    "priority": priority,
                    "assigned_team": assigned_team,
                    "approved": True,
                    "rationale": rationale,
                },
            )
            trace.append(f"mcp:assign_support_ticket({ticket_id})")
            ticket_dict = result["ticket"]
            log_dict = result["automation_log"]
        else:
            with self.session_factory() as db:
                ticket_obj, log_obj = assign_ticket_with_approval(
                    db=db,
                    ticket_id=ticket_id,
                    category=category,
                    priority=priority,
                    assigned_team=assigned_team,
                    approved=False,
                    rationale=rationale,
                )
                ticket_dict = {
                    "ticket_id": ticket_obj.ticket_id,
                    "description": ticket_obj.description,
                    "category": ticket_obj.category,
                    "priority": ticket_obj.priority,
                    "assigned_team": ticket_obj.assigned_team,
                    "status": ticket_obj.status,
                    "created_at": ticket_obj.created_at.isoformat(),
                }
                log_dict = {
                    "id": log_obj.id,
                    "ticket_id": log_obj.ticket_id,
                    "action": log_obj.action,
                    "status": log_obj.status,
                    "result": log_obj.result,
                    "created_at": log_obj.created_at.isoformat(),
                }

        metrics = self.mcp.call_tool("get_automation_metrics", {})
        trace.append("mcp:get_automation_metrics")
        return {
            "approved": approved,
            "ticket": ticket_dict,
            "automation_log": log_dict,
            "metrics": metrics,
            "tool_trace": trace,
        }

