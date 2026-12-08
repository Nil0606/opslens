"""Pydantic schemas for workflow analytics, activity ingestion, and employees."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class EmployeeResponse(BaseModel):
    """Employee record returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    employee_id: str
    name: str
    hourly_cost: float | None = None


class ActivityUploadResponse(BaseModel):
    """Summary of CSV ingestion and validation."""

    rows_inserted: int
    duplicates_skipped: int
    invalid_rows_rejected: int
    unknown_employee_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ScoringFactors(BaseModel):
    """Transparent breakdown of how an automation opportunity score is computed."""

    repetition_score: float = Field(description="0-100 score based on task frequency")
    time_score: float = Field(description="0-100 score based on total hours spent")
    predictability_score: float = Field(
        description="0-100 score based on outcome consistency, tool standardization, and rule-based nature"
    )
    outcome_consistency_pct: float
    dominant_tool_share_pct: float
    rule_based_keyword_match: bool
    weights: dict[str, float]
    rationale: str


class WorkflowMetric(BaseModel):
    """Aggregated analytics and opportunity ranking for one task type."""

    rank: int
    task_name: str
    frequency: int
    total_minutes: float
    total_hours: float
    estimated_labor_cost: float | None = None
    cost_status: Literal["available", "partial", "unavailable"]
    cost_label: str
    missing_rate_records: int = 0
    opportunity_score: float
    scoring_factors: ScoringFactors
    primary_tool: str
    outcome_breakdown: dict[str, int]


class WorkflowOverviewResponse(BaseModel):
    """Top-level KPIs and top automation opportunities for the Overview view."""

    total_activities: int
    unique_tasks: int
    total_minutes: float
    total_hours: float
    estimated_labor_cost: float | None = None
    cost_status: Literal["available", "partial", "unavailable"]
    cost_label: str
    date_range_start: datetime | None = None
    date_range_end: datetime | None = None
    top_opportunities: list[WorkflowMetric]


class WorkflowListResponse(BaseModel):
    """Ranked list of all analyzed workflow tasks."""

    total_activities: int
    workflows: list[WorkflowMetric]


class SampleLoadResponse(BaseModel):
    """Result of loading or resetting the synthetic sample datasets."""

    employees_loaded: int
    activities_loaded: int
    tickets_loaded: int
    message: str

