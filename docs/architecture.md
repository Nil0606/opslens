# OpsLens Architecture

## System Overview

OpsLens separates responsibilities cleanly across five layers:

```mermaid
flowchart TD
    UI["Streamlit Dashboard (frontend/app.py)"] --> API["FastAPI Backend (backend/main.py)"]
    API --> SVC["Analytics & Ticket Services (backend/services/)"]
    API --> AG["LangGraph Agents (backend/agents/)"]
    AG --> LLM["Provider-Neutral LLM Adapter (backend/services/llm_client.py)"]
    AG --> MCP["MCP Tool Interface (backend/mcp/server.py)"]
    SVC --> DB["SQLite + SQLAlchemy (backend/database/, backend/models/)"]
    MCP --> DB
```

## LangGraph vs. MCP

- **LangGraph** (`backend/agents/`) coordinates the multi-step workflow, state transitions, and human-in-the-loop pause/resume gate (`interrupt()` + `MemorySaver` + `Command(resume=...)`).
- **MCP** (`backend/mcp/server.py`, `backend/mcp/client.py`) exposes six callable tools (`analyze_workflow`, `calculate_task_cost`, `get_support_ticket`, `classify_support_ticket`, `assign_support_ticket`, `get_automation_metrics`) with validated arguments.

They are complementary: LangGraph orchestrates *when* steps and approvals happen; MCP standardizes *how* the agent accesses data and executes actions.

## Tool Safety Rule & Human-in-the-Loop Gate

1. `get_support_ticket` and `classify_support_ticket` are read-only / non-mutating and run before human review.
2. `SupportAutomationAgent.propose()` pauses at `human_approval_gate` via `interrupt(...)` without modifying the ticket's `assigned_team` or marking it `assigned`.
3. Only when a human explicitly submits `approved=True` does the agent resume and invoke `assign_support_ticket(..., approved=True)`.
4. Calling `assign_support_ticket` directly with `approved=False` raises a `ValueError` / `MCPToolExecutionError`.
5. Declined proposals leave the ticket unchanged and record a `declined` entry in `automation_logs`.

## Workflow Opportunity Heuristic

Each task group is scored on a transparent 0–100 scale:

$$\text{Opportunity Score} = 0.40 \times \text{Repetition} + 0.35 \times \text{Time Spent} + 0.25 \times \text{Predictability}$$

- **Repetition (40%)**: task frequency normalized to the most frequent task.
- **Time Spent (35%)**: total duration normalized to the highest-time task.
- **Predictability (25%)**: weighted combination of outcome consistency, dominant tool share, and rule-based task keywords.
- **Labor Cost**: computed as $\sum (\text{hours} \times \text{employee hourly cost})$. Missing hourly rates are never invented; affected tasks are explicitly labeled `unavailable` or `partial`.

