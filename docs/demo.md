# OpsLens Reviewer Demo Guide

Follow this 6-step walkthrough after starting both the FastAPI backend (`opslens-api`) and the Streamlit frontend (`streamlit run frontend/app.py`).

## 1. Load the Sample Activity Data
- Open the **Overview** tab.
- Click **Load / Reset Sample Dataset** in the sidebar (or inspect the preloaded data).
- **Point to communicate**: OpsLens starts from recorded work activity (`data/sample_work_activity.csv`, 150 rows), not a prewritten recommendation.

## 2. Inspect Repeated Tasks, Time, and Estimated Cost
- Switch to the **Workflow Analysis** tab.
- View the frequency and total-hours charts, ranked table, and scoring-factor breakdown for **Support Ticket Triage & Routing**.
- **Point to communicate**: The platform quantifies measurable workflow inefficiencies and exposes every scoring factor transparently.

## 3. Generate an AI Recommendation
- Open the **AI Recommendations** tab and click **Generate AI Workflow Recommendations**.
- Inspect the top recommendation, assumptions, expected impact (marked as an estimate), and MCP tool trace (`mcp:analyze_workflow` -> `mcp:calculate_task_cost`).
- **Point to communicate**: The LangGraph agent turns raw analytics into an actionable automation proposal.

## 4. Approve the Automation Proposal
- Click **Approve Proposal** on the top workflow recommendation.
- **Point to communicate**: A human remains in control of consequential automation decisions, and the approval is persisted to `automation_logs`.

## 5. Classify a Support Ticket
- Open the **Support Automation** tab.
- Optionally submit a new ticket under **Submit a New Sample Support Ticket**, or select an `open` ticket such as `TKT-1002`.
- Click **Classify Ticket with LangGraph + MCP** and review the proposed category, priority, destination team, and rationale.
- **Point to communicate**: The agent uses MCP tools to interpret and propose routing while pausing at the human approval gate before mutating any state.

## 6. Approve Assignment and Inspect the Execution Log
- Review or adjust the proposed fields, then click **Approve & Execute Assignment**.
- Inspect the updated ticket status (`assigned`), updated **Executed Automations** metric, and the **Automation Execution & Audit Log** table below.
- **Point to communicate**: Only after explicit approval is `assign_support_ticket` invoked via MCP, persisted to SQLite, and logged end-to-end.

