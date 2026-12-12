"""OpsLens Streamlit Dashboard entrypoint."""

from __future__ import annotations

from datetime import datetime, time
import os

import streamlit as st

from frontend.components import (
    BackendUnavailableError,
    OpsLensAPIClient,
    OpsLensClientError,
    render_ai_recommendations_section,
    render_overview_section,
    render_support_automation_section,
    render_workflow_analysis_section,
)

st.set_page_config(
    page_title="OpsLens — Workflow Intelligence & Support Automation",
    page_icon="🔍",
    layout="wide",
)

api_base_url = os.getenv("API_BASE_URL", "http://localhost:8000")
client = OpsLensAPIClient(base_url=api_base_url)

st.title("OpsLens — AI Workflow Intelligence & Support Automation")

with st.sidebar:
    st.header("Controls & Dataset")
    st.caption(f"Backend: `{api_base_url}`")

    backend_ok = False
    try:
        client.health_check()
        st.success("Backend connected")
        backend_ok = True
    except BackendUnavailableError as exc:
        st.error(str(exc))
    except OpsLensClientError as exc:
        st.error(str(exc))

    if backend_ok:
        if st.button("Load / Reset Sample Dataset", use_container_width=True):
            with st.spinner("Loading synthetic sample datasets..."):
                try:
                    res = client.load_sample_data(reset=True)
                    st.session_state.pop("wf_recommendations", None)
                    st.session_state.pop("active_proposal", None)
                    st.session_state.pop("last_ticket_result", None)
                    st.success(
                        f"Loaded {res['activities_loaded']} activities and "
                        f"{res['tickets_loaded']} tickets."
                    )
                    st.rerun()
                except OpsLensClientError as exc:
                    st.error(str(exc))

        st.markdown("---")
        st.subheader("Upload Activity CSV")
        uploaded_file = st.file_uploader(
            "Required columns: employee_id, task_name, duration_minutes, tool_name, timestamp, outcome",
            type=["csv"],
        )
        replace_existing = st.checkbox("Replace existing activities", value=False)
        if uploaded_file is not None and st.button("Ingest Uploaded CSV", use_container_width=True):
            with st.spinner("Validating and ingesting CSV..."):
                try:
                    upload_res = client.upload_activities_csv(
                        filename=uploaded_file.name,
                        content_bytes=uploaded_file.getvalue(),
                        replace_existing=replace_existing,
                    )
                    st.success(
                        f"Inserted {upload_res['rows_inserted']} row(s); "
                        f"skipped {upload_res['duplicates_skipped']} duplicate(s); "
                        f"rejected {upload_res['invalid_rows_rejected']} invalid row(s)."
                    )
                    for warning in upload_res.get("warnings", []):
                        st.warning(warning)
                except OpsLensClientError as exc:
                    st.error(str(exc))

        st.markdown("---")
        st.subheader("Date Range Filter")
        use_date_filter = st.checkbox("Filter analytics by date", value=False)
        start_iso: str | None = None
        end_iso: str | None = None
        if use_date_filter:
            d_start = st.date_input("Start date", value=datetime(2026, 11, 16).date())
            d_end = st.date_input("End date", value=datetime(2026, 12, 5).date())
            if d_start > d_end:
                st.warning("Start date must be on or before End date.")
            else:
                start_iso = datetime.combine(d_start, time.min).isoformat()
                end_iso = datetime.combine(d_end, time.max).isoformat()

        with st.expander("Discovered MCP Tools"):
            try:
                mcp_tools = client.list_mcp_tools()
                for tool in mcp_tools:
                    st.markdown(f"- `{tool['name']}`: {tool['description']}")
            except OpsLensClientError as exc:
                st.error(str(exc))
    else:
        start_iso = None
        end_iso = None

    st.markdown("---")
    st.caption(
        "MVP boundary: uses synthetic CSV data and a local support simulator. "
        "Time saved and labor costs are estimates."
    )

if not backend_ok:
    st.warning(
        "Start the FastAPI backend first (`opslens-api` or `uvicorn backend.main:app --reload`), "
        "then refresh this page."
    )
    st.stop()

try:
    overview_data = client.get_overview(start_date=start_iso, end_date=end_iso, top_n=3)
    workflows_data = client.get_workflows(start_date=start_iso, end_date=end_iso)
except OpsLensClientError as exc:
    st.error(str(exc))
    st.stop()

tab_overview, tab_analysis, tab_recs, tab_support = st.tabs(
    ["Overview", "Workflow Analysis", "AI Recommendations", "Support Automation"]
)

with tab_overview:
    render_overview_section(overview_data, workflows_data)

with tab_analysis:
    render_workflow_analysis_section(workflows_data)

with tab_recs:
    render_ai_recommendations_section(client, start_iso, end_iso)

with tab_support:
    render_support_automation_section(client)

