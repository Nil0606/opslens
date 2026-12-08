"""Synthetic sample data loader for employees, work activities, and support tickets."""

import csv
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import AutomationLog, Employee, SupportTicket, WorkActivity

SYNTHETIC_EMPLOYEES: list[dict[str, object]] = [
    {"employee_id": "EMP-001", "name": "Maya Lin", "hourly_cost": 42.0},
    {"employee_id": "EMP-002", "name": "Carlos Rivera", "hourly_cost": 46.0},
    {"employee_id": "EMP-003", "name": "Priya Nair", "hourly_cost": 38.0},
    {"employee_id": "EMP-004", "name": "Jordan Hayes", "hourly_cost": 44.0},
    {"employee_id": "EMP-005", "name": "Elena Novak", "hourly_cost": 52.0},
    {"employee_id": "EMP-006", "name": "Devon Brooks", "hourly_cost": 40.0},
    {"employee_id": "EMP-007", "name": "Hannah Kim", "hourly_cost": 48.0},
    {"employee_id": "EMP-008", "name": "Samir Patel", "hourly_cost": 55.0},
    {"employee_id": "EMP-009", "name": "Claire Foster", "hourly_cost": 36.0},
    {"employee_id": "EMP-010", "name": "Tariq Al-Mansoor", "hourly_cost": 50.0},
]


def seed_employees(db: Session) -> int:
    """Ensure synthetic employees exist in the database; returns number created."""
    existing_ids = set(db.scalars(select(Employee.employee_id)).all())
    created = 0
    for emp in SYNTHETIC_EMPLOYEES:
        if emp["employee_id"] not in existing_ids:
            db.add(Employee(**emp))
            created += 1
    db.flush()
    return created


def load_sample_datasets(db: Session, data_dir: Path | None = None, reset: bool = True) -> dict[str, int]:
    """Load synthetic employees, sample work activities, and sample support tickets."""
    target_dir = data_dir or get_settings().data_dir
    activity_csv = target_dir / "sample_work_activity.csv"
    tickets_csv = target_dir / "sample_support_tickets.csv"

    if reset:
        db.execute(delete(AutomationLog))
        db.execute(delete(WorkActivity))
        db.execute(delete(SupportTicket))
        db.execute(delete(Employee))
        db.flush()

    employees_loaded = seed_employees(db)

    activities_loaded = 0
    if activity_csv.exists():
        with activity_csv.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                db.add(
                    WorkActivity(
                        employee_id=row["employee_id"].strip(),
                        task_name=row["task_name"].strip(),
                        duration_minutes=float(row["duration_minutes"]),
                        tool_name=row["tool_name"].strip(),
                        timestamp=datetime.fromisoformat(row["timestamp"].strip()),
                        outcome=row["outcome"].strip(),
                    )
                )
                activities_loaded += 1

    tickets_loaded = 0
    if tickets_csv.exists():
        with tickets_csv.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                db.add(
                    SupportTicket(
                        ticket_id=row["ticket_id"].strip(),
                        description=row["description"].strip(),
                        category=row["category"].strip() or None,
                        priority=row["priority"].strip() or None,
                        assigned_team=row["assigned_team"].strip() or None,
                        status=(row["status"].strip() or "open"),
                        created_at=datetime.now(timezone.utc),
                    )
                )
                tickets_loaded += 1

    db.commit()
    return {
        "employees_loaded": employees_loaded,
        "activities_loaded": activities_loaded,
        "tickets_loaded": tickets_loaded,
    }


def seed_if_empty(db: Session, data_dir: Path | None = None) -> dict[str, int] | None:
    """Seed sample data only if the database has no work activities and no tickets."""
    activity_count = db.scalar(select(func.count()).select_from(WorkActivity)) or 0
    ticket_count = db.scalar(select(func.count()).select_from(SupportTicket)) or 0
    if activity_count == 0 and ticket_count == 0:
        return load_sample_datasets(db, data_dir=data_dir, reset=False)
    return None

