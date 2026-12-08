"""Workflow analytics, cost estimation, and CSV ingestion services."""

from __future__ import annotations

import io
import math
from collections import Counter, defaultdict
from datetime import datetime
from typing import Iterable

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload

from backend.models import Employee, WorkActivity
from backend.schemas import (
    ActivityUploadResponse,
    ScoringFactors,
    WorkflowListResponse,
    WorkflowMetric,
    WorkflowOverviewResponse,
)

REQUIRED_ACTIVITY_COLUMNS = {
    "employee_id",
    "task_name",
    "duration_minutes",
    "tool_name",
    "timestamp",
    "outcome",
}

OPPORTUNITY_WEIGHTS = {
    "repetition": 0.40,
    "time_spent": 0.35,
    "predictability": 0.25,
}

RULE_BASED_KEYWORDS = (
    "triage",
    "routing",
    "invoice",
    "reconcil",
    "access",
    "provision",
    "report",
    "checklist",
    "reset",
    "ticket",
    "billing",
    "intake",
    "audit",
)


def _activity_dedup_key(
    employee_id: str,
    task_name: str,
    duration_minutes: float,
    tool_name: str,
    timestamp: datetime,
    outcome: str,
) -> tuple[str, str, float, str, str, str]:
    return (
        employee_id,
        task_name,
        round(float(duration_minutes), 4),
        tool_name,
        timestamp.replace(microsecond=0).isoformat(),
        outcome,
    )


def ingest_activity_csv(
    db: Session,
    csv_bytes: bytes,
    replace_existing: bool = False,
) -> ActivityUploadResponse:
    """Validate and ingest a work-activity CSV into SQLite."""
    if not csv_bytes or not csv_bytes.strip():
        raise ValueError("Uploaded CSV file is empty.")

    try:
        df = pd.read_csv(io.BytesIO(csv_bytes))
    except pd.errors.EmptyDataError as exc:
        raise ValueError("Uploaded CSV file is empty.") from exc
    except Exception as exc:
        raise ValueError(f"Unable to parse CSV file: {exc}") from exc

    df.columns = [str(col).strip() for col in df.columns]
    missing_cols = REQUIRED_ACTIVITY_COLUMNS - set(df.columns)
    if missing_cols:
        raise ValueError(f"Missing required CSV columns: {', '.join(sorted(missing_cols))}")

    if df.empty:
        raise ValueError("CSV contains headers but zero activity rows.")

    if replace_existing:
        db.execute(delete(WorkActivity))
        db.flush()

    existing_keys: set[tuple[str, str, float, str, str, str]] = set()
    if not replace_existing:
        existing_rows = db.execute(
            select(
                WorkActivity.employee_id,
                WorkActivity.task_name,
                WorkActivity.duration_minutes,
                WorkActivity.tool_name,
                WorkActivity.timestamp,
                WorkActivity.outcome,
            )
        ).all()
        for row in existing_rows:
            existing_keys.add(_activity_dedup_key(*row))

    known_employees = set(db.scalars(select(Employee.employee_id)).all())
    unknown_employee_ids: list[str] = []
    seen_unknown: set[str] = set()
    warnings: list[str] = []

    rows_inserted = 0
    duplicates_skipped = 0
    invalid_rows_rejected = 0

    for idx, row in df.iterrows():
        row_num = int(idx) + 2  # 1-based line number including header
        emp_id = "" if pd.isna(row["employee_id"]) else str(row["employee_id"]).strip()
        task_name = "" if pd.isna(row["task_name"]) else str(row["task_name"]).strip()
        tool_name = "" if pd.isna(row["tool_name"]) else str(row["tool_name"]).strip()
        outcome = "" if pd.isna(row["outcome"]) else str(row["outcome"]).strip()

        if not emp_id or not task_name or not tool_name or not outcome:
            invalid_rows_rejected += 1
            warnings.append(f"Row {row_num}: missing required text field.")
            continue

        try:
            duration = float(row["duration_minutes"])
            if math.isnan(duration) or math.isinf(duration) or duration < 0:
                raise ValueError("Duration must be non-negative")
        except (TypeError, ValueError):
            invalid_rows_rejected += 1
            warnings.append(f"Row {row_num}: invalid duration_minutes '{row['duration_minutes']}'.")
            continue

        raw_ts = row["timestamp"]
        if pd.isna(raw_ts):
            invalid_rows_rejected += 1
            warnings.append(f"Row {row_num}: missing timestamp.")
            continue
        try:
            parsed_ts = pd.to_datetime(str(raw_ts).strip(), errors="raise")
            if pd.isna(parsed_ts):
                raise ValueError("NaT")
            timestamp = parsed_ts.to_pydatetime().replace(tzinfo=None)
        except Exception:
            invalid_rows_rejected += 1
            warnings.append(f"Row {row_num}: invalid timestamp '{raw_ts}'.")
            continue

        dedup_key = _activity_dedup_key(emp_id, task_name, duration, tool_name, timestamp, outcome)
        if dedup_key in existing_keys:
            duplicates_skipped += 1
            continue
        existing_keys.add(dedup_key)

        if emp_id not in known_employees:
            db.add(Employee(employee_id=emp_id, name=f"Unknown ({emp_id})", hourly_cost=None))
            known_employees.add(emp_id)
            if emp_id not in seen_unknown:
                unknown_employee_ids.append(emp_id)
                seen_unknown.add(emp_id)

        db.add(
            WorkActivity(
                employee_id=emp_id,
                task_name=task_name,
                duration_minutes=duration,
                tool_name=tool_name,
                timestamp=timestamp,
                outcome=outcome,
            )
        )
        rows_inserted += 1

    if unknown_employee_ids:
        warnings.append(
            f"Unknown employee IDs registered without hourly cost (cost estimates marked unavailable/partial): "
            f"{', '.join(unknown_employee_ids)}"
        )
    if duplicates_skipped:
        warnings.append(f"Skipped {duplicates_skipped} duplicate activity record(s).")

    db.commit()
    return ActivityUploadResponse(
        rows_inserted=rows_inserted,
        duplicates_skipped=duplicates_skipped,
        invalid_rows_rejected=invalid_rows_rejected,
        unknown_employee_ids=unknown_employee_ids,
        warnings=warnings,
    )


def _fetch_filtered_activities(
    db: Session,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    task_name: str | None = None,
) -> list[WorkActivity]:
    stmt = select(WorkActivity).options(joinedload(WorkActivity.employee))
    if start_date is not None:
        stmt = stmt.where(WorkActivity.timestamp >= start_date.replace(tzinfo=None))
    if end_date is not None:
        stmt = stmt.where(WorkActivity.timestamp <= end_date.replace(tzinfo=None))
    if task_name:
        stmt = stmt.where(WorkActivity.task_name == task_name)
    return list(db.scalars(stmt).all())


def _summarize_cost(activities: Iterable[WorkActivity]) -> tuple[float | None, str, str, int]:
    """Compute estimated labor cost without inventing missing hourly rates."""
    known_cost = 0.0
    known_count = 0
    missing_count = 0

    for act in activities:
        rate = act.employee.hourly_cost if act.employee is not None else None
        if rate is None:
            missing_count += 1
        else:
            known_cost += (act.duration_minutes / 60.0) * rate
            known_count += 1

    total_count = known_count + missing_count
    if total_count == 0:
        return None, "unavailable", "Unavailable (no activity data)", 0
    if known_count == 0:
        return None, "unavailable", "Unavailable (missing hourly rate)", missing_count
    if missing_count > 0:
        rounded = round(known_cost, 2)
        return (
            rounded,
            "partial",
            f"${rounded:,.2f} (partial est.; missing rate for {missing_count}/{total_count} records)",
            missing_count,
        )
    rounded = round(known_cost, 2)
    return rounded, "available", f"${rounded:,.2f} (est.)", 0


def _score_task_group(
    task_name: str,
    rows: list[WorkActivity],
    max_frequency: int,
    max_minutes: float,
) -> tuple[float, ScoringFactors, str, dict[str, int]]:
    frequency = len(rows)
    total_minutes = sum(r.duration_minutes for r in rows)
    total_hours = total_minutes / 60.0

    repetition_score = round((frequency / max_frequency) * 100.0, 1) if max_frequency > 0 else 0.0
    time_score = round((total_minutes / max_minutes) * 100.0, 1) if max_minutes > 0 else 0.0

    outcome_counts = Counter(r.outcome for r in rows)
    tool_counts = Counter(r.tool_name for r in rows)
    dominant_outcome_share = (max(outcome_counts.values()) / frequency) * 100.0
    dominant_tool, dominant_tool_count = tool_counts.most_common(1)[0]
    dominant_tool_share = (dominant_tool_count / frequency) * 100.0

    lowered = task_name.lower()
    rule_match = any(kw in lowered for kw in RULE_BASED_KEYWORDS)
    predictability_raw = (
        0.45 * dominant_outcome_share
        + 0.35 * dominant_tool_share
        + (20.0 if rule_match else 0.0)
    )
    predictability_score = round(min(100.0, predictability_raw), 1)

    opportunity_score = round(
        OPPORTUNITY_WEIGHTS["repetition"] * repetition_score
        + OPPORTUNITY_WEIGHTS["time_spent"] * time_score
        + OPPORTUNITY_WEIGHTS["predictability"] * predictability_score,
        1,
    )

    rationale = (
        f"Frequency {frequency}x ({repetition_score}/100), "
        f"{total_hours:.1f} hrs total ({time_score}/100), "
        f"predictability {predictability_score}/100 "
        f"({dominant_outcome_share:.0f}% outcome consistency, "
        f"{dominant_tool_share:.0f}% '{dominant_tool}' tool share"
        f"{', rule-based keywords matched' if rule_match else ''})."
    )

    factors = ScoringFactors(
        repetition_score=repetition_score,
        time_score=time_score,
        predictability_score=predictability_score,
        outcome_consistency_pct=round(dominant_outcome_share, 1),
        dominant_tool_share_pct=round(dominant_tool_share, 1),
        rule_based_keyword_match=rule_match,
        weights=OPPORTUNITY_WEIGHTS,
        rationale=rationale,
    )
    return opportunity_score, factors, dominant_tool, dict(outcome_counts)


def compute_workflow_analytics(
    db: Session,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    task_name: str | None = None,
) -> WorkflowListResponse:
    """Aggregate task frequency, time, labor cost, and ranked automation opportunities."""
    activities = _fetch_filtered_activities(
        db,
        start_date=start_date,
        end_date=end_date,
        task_name=task_name,
    )
    if not activities:
        return WorkflowListResponse(total_activities=0, workflows=[])

    grouped: dict[str, list[WorkActivity]] = defaultdict(list)
    for act in activities:
        grouped[act.task_name].append(act)

    max_frequency = max(len(rows) for rows in grouped.values())
    max_minutes = max(sum(r.duration_minutes for r in rows) for rows in grouped.values())

    unsorted_metrics: list[WorkflowMetric] = []
    for t_name, rows in grouped.items():
        total_minutes = round(sum(r.duration_minutes for r in rows), 2)
        total_hours = round(total_minutes / 60.0, 2)
        est_cost, cost_status, cost_label, missing_rates = _summarize_cost(rows)
        opp_score, factors, primary_tool, outcome_breakdown = _score_task_group(
            t_name,
            rows,
            max_frequency=max_frequency,
            max_minutes=max_minutes,
        )
        unsorted_metrics.append(
            WorkflowMetric(
                rank=0,
                task_name=t_name,
                frequency=len(rows),
                total_minutes=total_minutes,
                total_hours=total_hours,
                estimated_labor_cost=est_cost,
                cost_status=cost_status,
                cost_label=cost_label,
                missing_rate_records=missing_rates,
                opportunity_score=opp_score,
                scoring_factors=factors,
                primary_tool=primary_tool,
                outcome_breakdown=outcome_breakdown,
            )
        )

    unsorted_metrics.sort(
        key=lambda m: (m.opportunity_score, m.total_minutes, m.frequency),
        reverse=True,
    )
    ranked = [
        metric.model_copy(update={"rank": idx})
        for idx, metric in enumerate(unsorted_metrics, start=1)
    ]
    return WorkflowListResponse(total_activities=len(activities), workflows=ranked)


def compute_overview(
    db: Session,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    top_n: int = 3,
) -> WorkflowOverviewResponse:
    """Compute top-level KPIs and top automation opportunities."""
    activities = _fetch_filtered_activities(db, start_date=start_date, end_date=end_date)
    workflow_list = compute_workflow_analytics(db, start_date=start_date, end_date=end_date)

    total_minutes = round(sum(a.duration_minutes for a in activities), 2)
    total_hours = round(total_minutes / 60.0, 2)
    est_cost, cost_status, cost_label, _ = _summarize_cost(activities)

    timestamps = [a.timestamp for a in activities]
    return WorkflowOverviewResponse(
        total_activities=len(activities),
        unique_tasks=len(workflow_list.workflows),
        total_minutes=total_minutes,
        total_hours=total_hours,
        estimated_labor_cost=est_cost,
        cost_status=cost_status,
        cost_label=cost_label,
        date_range_start=min(timestamps) if timestamps else None,
        date_range_end=max(timestamps) if timestamps else None,
        top_opportunities=workflow_list.workflows[:top_n],
    )

