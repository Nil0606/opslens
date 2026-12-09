"""Modular Streamlit rendering functions for the four OpsLens dashboard sections."""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.components.api_client import OpsLensAPIClient, OpsLensClientError

CATEGORY_OPTIONS = [
    "Account access",
    "Billing",
    "Technical issue",
    "Bug",
    "Feature request",
]
PRIORITY_OPTIONS = ["low", "medium", "high", "critical"]
CATEGORY_DEFAULT_TEAM = {
    "Account access": "Account Support",
    "Billing": "Billing Support",
    "Technical issue": "Technical Support",
    "Bug": "Engineering Support",
    "Feature request": "Product Team",
}


def render_overview_section(
    overview: dict[str, Any],
    workflows_payload: dict[str, Any],
) -> None:
    """Render Section 1: Overview KPIs and top automation opportunities."""
    st.subheader("Overview")
    st.caption(
        "Metrics are computed from synthetic/uploaded activity records. "
        "All labor cost and time savings figures are estimates."
    )

    if overview.get("total_activities", 0) == 0:
        st.info(
            "No work-activity records match the current filter. "
            "Load the synthetic sample dataset or adjust the date range in the sidebar."
        )
        return

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Activities", f"{overview['total_activities']}")
    col2.metric("Total Time Spent", f"{overview['total_hours']:.1f} hrs")
    col3.metric("Estimated Labor Cost", overview["cost_label"])

    top_opps = overview.get("top_opportunities", [])
    if top_opps:
        col4.metric(
            "Top Opportunity",
            f"{top_opps[0]['opportunity_score']:.1f}/100",
            delta=top_opps[0]["task_name"],
            delta_color="off",
        )
    else:
        col4.metric("Top Opportunity", "N/A")

    if overview.get("cost_status") in {"partial", "unavailable"}:
        st.warning(
            f"Cost visibility notice: {overview['cost_label']}. "
            "Missing hourly rates are never invented."
        )

    st.markdown("#### Top Ranked Automation Opportunities")
    if top_opps:
        df_top = pd.DataFrame(
            [
                {
                    "Rank": opp["rank"],
                    "Task": opp["task_name"],
                    "Frequency": opp["frequency"],
                    "Total Hours": opp["total_hours"],
                    "Estimated Cost": opp["cost_label"],
                    "Opportunity Score": opp["opportunity_score"],
                    "Primary Tool": opp["primary_tool"],
                }
                for opp in top_opps
            ]
        )
        st.dataframe(df_top, use_container_width=True, hide_index=True)

    workflows = workflows_payload.get("workflows", [])
    if workflows:
        df_chart = pd.DataFrame(
            [
                {
                    "Task": w["task_name"],
                    "Opportunity Score": w["opportunity_score"],
                    "Total Hours": w["total_hours"],
                }
                for w in workflows
            ]
        )
        fig = px.bar(
            df_chart,
            x="Opportunity Score",
            y="Task",
            orientation="h",
            text="Opportunity Score",
            color="Total Hours",
            title="Automation Opportunity Score by Task",
        )
        fig.update_layout(yaxis={"categoryorder": "total ascending"}, height=360)
        st.plotly_chart(fig, use_container_width=True)


def render_workflow_analysis_section(workflows_payload: dict[str, Any]) -> None:
    """Render Section 2: Task frequency, time distribution, and scoring factors."""
    st.subheader("Workflow Analysis")
    workflows = workflows_payload.get("workflows", [])
    if not workflows:
        st.info("No workflow metrics available. Load sample data or upload a CSV first.")
        return

    df = pd.DataFrame(
        [
            {
                "Rank": w["rank"],
                "Task Name": w["task_name"],
                "Frequency": w["frequency"],
                "Total Minutes": w["total_minutes"],
                "Total Hours": w["total_hours"],
                "Estimated Labor Cost": w["cost_label"],
                "Opportunity Score": w["opportunity_score"],
                "Primary Tool": w["primary_tool"],
            }
            for w in workflows
        ]
    )

    c1, c2 = st.columns(2)
    with c1:
        fig_freq = px.bar(
            df,
            x="Task Name",
            y="Frequency",
            text="Frequency",
            title="Task Frequency (Repetitions)",
        )
        fig_freq.update_layout(xaxis_tickangle=-25, height=350)
        st.plotly_chart(fig_freq, use_container_width=True)

    with c2:
        fig_time = px.bar(
            df,
            x="Task Name",
            y="Total Hours",
            text="Total Hours",
            title="Total Time Distribution (Hours)",
        )
        fig_time.update_layout(xaxis_tickangle=-25, height=350)
        st.plotly_chart(fig_time, use_container_width=True)

    st.markdown("#### Ranked Workflow Table")
    st.dataframe(df, use_container_width=True, hide_index=True)

    st.markdown("#### Inspect Scoring Factors & Outcome Breakdown")
    selected_task = st.selectbox(
        "Select a task to inspect transparent heuristic factors",
        options=[w["task_name"] for w in workflows],
    )
    chosen = next(w for w in workflows if w["task_name"] == selected_task)
    factors = chosen["scoring_factors"]

    f1, f2, f3, f4 = st.columns(4)
    f1.metric("Opportunity Score", f"{chosen['opportunity_score']}/100")
    f2.metric("Repetition (40%)", f"{factors['repetition_score']}/100")
    f3.metric("Time Spent (35%)", f"{factors['time_score']}/100")
    f4.metric("Predictability (25%)", f"{factors['predictability_score']}/100")

    st.write(f"**Scoring rationale:** {factors['rationale']}")
    st.write(
        f"**Details:** Outcome consistency: `{factors['outcome_consistency_pct']}%` | "
        f"Dominant tool share: `{factors['dominant_tool_share_pct']}%` | "
        f"Rule-based keywords matched: `{factors['rule_based_keyword_match']}`"
    )

    outcomes = chosen.get("outcome_breakdown", {})
    if outcomes:
        outcome_df = pd.DataFrame(
            [{"Outcome": k, "Count": v} for k, v in outcomes.items()]
        )
        fig_out = px.bar(
            outcome_df,
            x="Outcome",
            y="Count",
            text="Count",
            title=f"Outcome Distribution — {selected_task}",
            height=260,
        )
        st.plotly_chart(fig_out, use_container_width=True)


def render_ai_recommendations_section(
    client: OpsLensAPIClient,
    start_iso: str | None,
    end_iso: str | None,
) -> None:
    """Render Section 3: LangGraph workflow recommendations and proposal approval."""
    st.subheader("AI Recommendations")
    st.caption(
        "Runs the LangGraph Workflow Intelligence Agent using MCP tools (`analyze_workflow`, "
        "`calculate_task_cost`) to interpret metrics and propose automations."
    )

    if st.button("Generate AI Workflow Recommendations", type="primary"):
        with st.spinner("Running LangGraph workflow intelligence agent..."):
            try:
                st.session_state["wf_recommendations"] = client.get_recommendations(
                    start_date=start_iso,
                    end_date=end_iso,
                    top_n=3,
                )
            except OpsLensClientError as exc:
                st.error(str(exc))

    rec_payload = st.session_state.get("wf_recommendations")
    if not rec_payload:
        st.info("Click **Generate AI Workflow Recommendations** to run the LangGraph agent.")
        return

    st.success(rec_payload["summary"])
    trace = rec_payload.get("tool_trace", [])
    if trace:
        st.caption(f"MCP tool trace: `{' -> '.join(trace)}`")

    recs = rec_payload.get("recommendations", [])
    if not recs:
        st.warning("No recommendations generated because no activity records were found.")
        return

    for idx, rec in enumerate(recs):
        with st.expander(
            f"#{idx + 1}: {rec['task_name']} (Score: {rec['opportunity_score']}/100)",
            expanded=(idx == 0),
        ):
            st.markdown(f"**Recommended automation:** {rec['recommended_automation']}")
            st.markdown(f"**Rationale:** {rec['rationale']}")
            st.markdown(f"**Expected impact:** {rec['expected_impact']}")
            st.markdown(f"**Suggested next action:** {rec['suggested_next_action']}")
            st.markdown("**Assumptions:**")
            for assumption in rec.get("assumptions", []):
                st.markdown(f"- {assumption}")

            note = st.text_input(
                "Reviewer note (optional)",
                key=f"rec_note_{idx}",
                placeholder="e.g. Approved for support automation pilot",
            )
            b1, b2 = st.columns(2)
            with b1:
                if st.button("Approve Proposal", key=f"approve_rec_{idx}", type="primary"):
                    try:
                        log = client.decide_recommendation(
                            task_name=rec["task_name"],
                            recommended_automation=rec["recommended_automation"],
                            approved=True,
                            reviewer_note=note or None,
                        )
                        st.success(f"Recorded approval (Log #{log['id']}).")
                    except OpsLensClientError as exc:
                        st.error(str(exc))
            with b2:
                if st.button("Reject Proposal", key=f"reject_rec_{idx}"):
                    try:
                        log = client.decide_recommendation(
                            task_name=rec["task_name"],
                            recommended_automation=rec["recommended_automation"],
                            approved=False,
                            reviewer_note=note or None,
                        )
                        st.warning(f"Recorded rejection (Log #{log['id']}).")
                    except OpsLensClientError as exc:
                        st.error(str(exc))


def render_support_automation_section(client: OpsLensAPIClient) -> None:
    """Render Section 4: End-to-end support ticket classification, approval, and logs."""
    st.subheader("Support Ticket Automation")
    st.caption(
        "Primary MVP demo: LangGraph classifies the ticket, pauses for explicit human approval, "
        "and only calls the MCP assignment tool (`assign_support_ticket`) if approved."
    )

    try:
        metrics = client.get_automation_metrics()
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Total Tickets", metrics["total_tickets"])
        m2.metric("Open", metrics["open_tickets"])
        m3.metric("Assigned", metrics["assigned_tickets"])
        m4.metric("Executed Automations", metrics["executed_count"])
        m5.metric("Declined Proposals", metrics["declined_count"])
    except OpsLensClientError as exc:
        st.error(str(exc))
        return

    with st.expander("Submit a New Sample Support Ticket"):
        with st.form("create_ticket_form", clear_on_submit=True):
            new_desc = st.text_area(
                "Ticket description",
                placeholder="e.g. Customer reports duplicate charge of $99 on invoice INV-402.",
            )
            submitted = st.form_submit_button("Create Ticket")
            if submitted:
                if not new_desc.strip():
                    st.warning("Please enter a ticket description.")
                else:
                    try:
                        created = client.create_ticket(description=new_desc)
                        st.session_state["selected_ticket_id"] = created["ticket_id"]
                        st.session_state.pop("active_proposal", None)
                        st.success(f"Created ticket `{created['ticket_id']}`.")
                        st.rerun()
                    except OpsLensClientError as exc:
                        st.error(str(exc))

    status_filter = st.selectbox(
        "Filter ticket queue by status",
        options=["open", "assigned", "resolved", "All"],
        index=0,
    )
    try:
        tickets = client.list_tickets(status=None if status_filter == "All" else status_filter)
    except OpsLensClientError as exc:
        st.error(str(exc))
        return

    if not tickets:
        st.info(f"No tickets with status '{status_filter}'.")
    else:
        df_tickets = pd.DataFrame(
            [
                {
                    "Ticket ID": t["ticket_id"],
                    "Status": t["status"],
                    "Category": t["category"] or "—",
                    "Priority": t["priority"] or "—",
                    "Assigned Team": t["assigned_team"] or "—",
                    "Description": t["description"],
                }
                for t in tickets
            ]
        )
        st.dataframe(df_tickets, use_container_width=True, hide_index=True)

        ticket_ids = [t["ticket_id"] for t in tickets]
        default_idx = 0
        preferred = st.session_state.get("selected_ticket_id")
        if preferred in ticket_ids:
            default_idx = ticket_ids.index(preferred)

        chosen_id = st.selectbox(
            "Select a ticket to classify and route",
            options=ticket_ids,
            index=default_idx,
        )
        st.session_state["selected_ticket_id"] = chosen_id
        chosen_ticket = next(t for t in tickets if t["ticket_id"] == chosen_id)
        st.info(f"**{chosen_ticket['ticket_id']}** ({chosen_ticket['status']}): {chosen_ticket['description']}")

        if st.button("Classify Ticket with LangGraph + MCP", type="primary"):
            with st.spinner(f"Classifying {chosen_id} via LangGraph and MCP..."):
                try:
                    st.session_state["active_proposal"] = client.propose_ticket(chosen_id)
                except OpsLensClientError as exc:
                    st.error(str(exc))

        proposal = st.session_state.get("active_proposal")
        if proposal and proposal["ticket"]["ticket_id"] == chosen_id:
            st.markdown("#### Proposed Routing (Awaiting Human Approval)")
            if proposal.get("ambiguous"):
                st.warning(
                    "Low-confidence / ambiguous classification flagged — please verify fields before approving."
                )

            p1, p2, p3 = st.columns(3)
            p1.metric("Proposed Category", proposal["proposed_category"])
            p2.metric("Proposed Priority", proposal["proposed_priority"])
            p3.metric("Confidence", f"{proposal['confidence']:.0%}")

            st.write(f"**Rationale:** {proposal['rationale']}")
            if proposal.get("tool_trace"):
                st.caption(f"MCP tool trace: `{' -> '.join(proposal['tool_trace'])}`")

            cat_index = (
                CATEGORY_OPTIONS.index(proposal["proposed_category"])
                if proposal["proposed_category"] in CATEGORY_OPTIONS
                else 0
            )
            prio_index = (
                PRIORITY_OPTIONS.index(proposal["proposed_priority"])
                if proposal["proposed_priority"] in PRIORITY_OPTIONS
                else 1
            )

            e1, e2, e3 = st.columns(3)
            with e1:
                selected_cat = st.selectbox(
                    "Category",
                    options=CATEGORY_OPTIONS,
                    index=cat_index,
                    key=f"cat_{proposal['thread_id']}",
                )
            with e2:
                selected_prio = st.selectbox(
                    "Priority",
                    options=PRIORITY_OPTIONS,
                    index=prio_index,
                    key=f"prio_{proposal['thread_id']}",
                )
            with e3:
                default_team = (
                    proposal["proposed_team"]
                    if selected_cat == proposal["proposed_category"]
                    else CATEGORY_DEFAULT_TEAM[selected_cat]
                )
                selected_team = st.text_input(
                    "Assigned Team",
                    value=default_team,
                    key=f"team_{proposal['thread_id']}",
                )

            a1, a2 = st.columns(2)
            with a1:
                if st.button("Approve & Execute Assignment", type="primary", key=f"exec_{proposal['thread_id']}"):
                    with st.spinner("Executing MCP assignment tool..."):
                        try:
                            res = client.approve_ticket(
                                ticket_id=chosen_id,
                                category=selected_cat,
                                priority=selected_prio,
                                assigned_team=selected_team,
                                approved=True,
                                rationale=proposal["rationale"],
                                thread_id=proposal["thread_id"],
                            )
                            st.session_state["last_ticket_result"] = res
                            st.session_state.pop("active_proposal", None)
                            st.rerun()
                        except OpsLensClientError as exc:
                            st.error(str(exc))
            with a2:
                if st.button("Decline Proposal", key=f"decl_{proposal['thread_id']}"):
                    try:
                        res = client.approve_ticket(
                            ticket_id=chosen_id,
                            category=selected_cat,
                            priority=selected_prio,
                            assigned_team=selected_team,
                            approved=False,
                            rationale=proposal["rationale"],
                            thread_id=proposal["thread_id"],
                        )
                        st.session_state["last_ticket_result"] = res
                        st.session_state.pop("active_proposal", None)
                        st.rerun()
                    except OpsLensClientError as exc:
                        st.error(str(exc))

    last_res = st.session_state.get("last_ticket_result")
    if last_res:
        if last_res["approved"]:
            st.success(last_res["automation_log"]["result"])
        else:
            st.warning(last_res["automation_log"]["result"])
        if last_res.get("tool_trace"):
            st.caption(f"Execution tool trace: `{' -> '.join(last_res['tool_trace'])}`")

    st.markdown("#### Automation Execution & Audit Log")
    try:
        logs = client.list_logs()
        if not logs:
            st.info("No automation log entries recorded yet.")
        else:
            df_logs = pd.DataFrame(
                [
                    {
                        "ID": entry["id"],
                        "Ticket": entry["ticket_id"] or "—",
                        "Action": entry["action"],
                        "Status": entry["status"],
                        "Result": entry["result"],
                        "Timestamp": entry["created_at"],
                    }
                    for entry in logs[:25]
                ]
            )
            st.dataframe(df_logs, use_container_width=True, hide_index=True)
    except OpsLensClientError as exc:
        st.error(str(exc))

