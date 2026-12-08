"""FastAPI routes for workflow analytics, activity ingestion, and sample data."""

from datetime import datetime
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db, load_sample_datasets
from backend.models import Employee
from backend.schemas import (
    ActivityUploadResponse,
    EmployeeResponse,
    SampleLoadResponse,
    WorkflowListResponse,
    WorkflowOverviewResponse,
)
from backend.services import compute_overview, compute_workflow_analytics, ingest_activity_csv

router = APIRouter(tags=["analytics"])


@router.post("/api/data/load-sample", response_model=SampleLoadResponse)
def load_sample_data(
    reset: bool = Query(default=True, description="Reset existing tables before loading sample CSVs"),
    db: Session = Depends(get_db),
) -> SampleLoadResponse:
    """Load or reset synthetic sample employees, work activities, and support tickets."""
    counts = load_sample_datasets(db, reset=reset)
    return SampleLoadResponse(
        employees_loaded=counts["employees_loaded"],
        activities_loaded=counts["activities_loaded"],
        tickets_loaded=counts["tickets_loaded"],
        message="Synthetic sample datasets loaded successfully.",
    )


@router.post("/api/activities/upload", response_model=ActivityUploadResponse)
async def upload_activities_csv(
    file: UploadFile = File(...),
    replace_existing: bool = Query(
        default=False,
        description="Replace existing work activities before ingesting this CSV",
    ),
    db: Session = Depends(get_db),
) -> ActivityUploadResponse:
    """Validate and ingest a work-activity CSV file."""
    content = await file.read()
    try:
        return ingest_activity_csv(db, content, replace_existing=replace_existing)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/analytics/overview", response_model=WorkflowOverviewResponse)
def get_analytics_overview(
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    top_n: int = Query(default=3, ge=1, le=20),
    db: Session = Depends(get_db),
) -> WorkflowOverviewResponse:
    """Return overview KPIs and top ranked automation opportunities."""
    return compute_overview(db, start_date=start_date, end_date=end_date, top_n=top_n)


@router.get("/api/analytics/workflows", response_model=WorkflowListResponse)
def get_workflow_analytics(
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    task_name: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> WorkflowListResponse:
    """Return task frequency, time totals, estimated labor cost, and opportunity scores."""
    return compute_workflow_analytics(
        db,
        start_date=start_date,
        end_date=end_date,
        task_name=task_name,
    )


@router.get("/api/employees", response_model=list[EmployeeResponse])
def list_employees(db: Session = Depends(get_db)) -> list[EmployeeResponse]:
    """List synthetic employees and their hourly cost rates."""
    rows = db.scalars(select(Employee).order_by(Employee.employee_id)).all()
    return [EmployeeResponse.model_validate(row) for row in rows]

