# OpsLens

AI-powered workflow intelligence and support-ticket automation platform built with **FastAPI**, **LangGraph**, **MCP**, **SQLite/SQLAlchemy**, **Pandas/Plotly**, and **Streamlit**.

## Capabilities

1. **Workflow Intelligence**: Ingests work-activity CSVs, computes task frequency, total hours, estimated labor cost (never inventing missing hourly rates), and transparent automation opportunity scores.
2. **AI Recommendations**: Runs a LangGraph `WorkflowIntelligenceAgent` backed by MCP analytics tools to explain top automation opportunities with explicit assumptions and estimated impact.
3. **Support Ticket Automation**: Runs a LangGraph `SupportAutomationAgent` with a mandatory human-in-the-loop `interrupt()` gate before invoking the MCP `assign_support_ticket` tool, persisting ticket updates and audit logs to SQLite.

## Repository Structure

```text
opslens/
├── frontend/
│   ├── app.py                  # Streamlit 4-section dashboard
│   └── components/             # API client & UI section renderers
├── backend/
│   ├── main.py                 # FastAPI entrypoint
│   ├── config.py               # Provider-neutral settings
│   ├── api/                    # REST routes (analytics, tickets, agents, MCP)
│   ├── services/               # Analytics, ticket simulator, LLM adapter
│   ├── agents/                 # LangGraph workflow & support agents
│   ├── mcp/                    # MCPServer (6 tools) & MCPToolClient
│   ├── database/               # SQLite engine, session, sample seeding
│   ├── models/                 # SQLAlchemy ORM tables
│   └── schemas/                # Pydantic request/response schemas
├── data/
│   ├── sample_work_activity.csv
│   └── sample_support_tickets.csv
├── docs/
│   ├── architecture.md
│   └── demo.md
├── tests/
├── pyproject.toml
├── requirements.txt
└── .env.example
```

## Setup

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -r requirements.txt
uv pip install -e .
cp .env.example .env
```

### Provider-Neutral LLM Configuration

OpsLens keeps LLM configuration provider-neutral via `.env`:

```env
LLM_PROVIDER=mock   # mock | openai | anthropic | gemini
LLM_API_KEY=
LLM_MODEL=
```

- When `LLM_PROVIDER=mock` or `LLM_API_KEY` is empty, OpsLens uses a deterministic rule-based classifier and recommendation generator so the full demo runs out of the box without API keys.
- When configured with `openai`, `anthropic`, or `gemini`, malformed LLM responses or provider errors automatically fall back safely without crashing the workflow.
- **Never commit `.env` or real secrets.**

## Running Locally

1. **Start the FastAPI backend** (auto-initializes SQLite and seeds sample CSVs on first startup):
   ```bash
   opslens-api
   # or: uvicorn backend.main:app --reload
   ```
   API docs are available at http://localhost:8000/docs.

2. **Start the Streamlit dashboard** (in a second terminal with `.venv` activated):
   ```bash
   streamlit run frontend/app.py
   ```
   Dashboard opens at http://localhost:8501.

3. **Optional — Run the standalone MCP server over stdio**:
   ```bash
   python -m backend.mcp.server
   ```

## Running Tests

```bash
pytest -v
```

## MVP Boundaries & Limitations

- Uses **synthetic CSV datasets** (`data/sample_work_activity.csv` and `data/sample_support_tickets.csv`); no real employee desktop activity is captured.
- Uses a **local SQLite support-system simulator** rather than production Jira, Zendesk, Slack, or email integrations.
- **Human-in-the-loop approval** is strictly required before executing ticket assignment.
- All time-saved and labor-cost figures are **estimates** derived from sample or uploaded activity data; missing hourly rates are explicitly reported as unavailable.

## Additional Documentation

- [Architecture Notes & Diagrams](docs/architecture.md)
- [Reviewer Demo Walkthrough](docs/demo.md)
