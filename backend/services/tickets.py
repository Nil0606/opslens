"""Support ticket simulator operations, validation, and automation audit logging."""

from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import AutomationLog, SupportTicket
from backend.services.llm_client import CATEGORY_TO_TEAM, VALID_CATEGORIES, VALID_PRIORITIES


def get_ticket_by_id(db: Session, ticket_id: str) -> SupportTicket:
    """Fetch a support ticket by ID or raise ValueError if not found."""
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise ValueError(f"Ticket '{ticket_id}' not found.")
    return ticket


def create_support_ticket(
    db: Session,
    description: str,
    ticket_id: str | None = None,
    category: str | None = None,
    priority: str | None = None,
    assigned_team: str | None = None,
    status: str = "open",
) -> SupportTicket:
    """Create a new support ticket in the local simulator."""
    clean_desc = description.strip()
    if not clean_desc:
        raise ValueError("Ticket description cannot be empty.")

    if category is not None and category.strip() and category.strip() not in VALID_CATEGORIES:
        raise ValueError(
            f"Invalid category '{category}'. Must be one of: {', '.join(VALID_CATEGORIES)}."
        )
    if priority is not None and priority.strip() and priority.strip().lower() not in VALID_PRIORITIES:
        raise ValueError(
            f"Invalid priority '{priority}'. Must be one of: {', '.join(VALID_PRIORITIES)}."
        )

    final_id = (ticket_id or "").strip()
    if not final_id:
        count = db.scalar(select(func.count()).select_from(SupportTicket)) or 0
        candidate_num = 1001 + count
        while db.get(SupportTicket, f"TKT-{candidate_num}") is not None:
            candidate_num += 1
        final_id = f"TKT-{candidate_num}"
    elif db.get(SupportTicket, final_id) is not None:
        raise ValueError(f"Ticket '{final_id}' already exists.")

    ticket = SupportTicket(
        ticket_id=final_id,
        description=clean_desc,
        category=category.strip() if category and category.strip() else None,
        priority=priority.strip().lower() if priority and priority.strip() else None,
        assigned_team=assigned_team.strip() if assigned_team and assigned_team.strip() else None,
        status=status.strip() or "open",
        created_at=datetime.now(timezone.utc),
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return ticket


def validate_assignment_args(category: str, priority: str, assigned_team: str) -> tuple[str, str, str]:
    """Validate classification and assignment arguments."""
    clean_cat = category.strip()
    clean_prio = priority.strip().lower()
    clean_team = assigned_team.strip()

    if clean_cat not in CATEGORY_TO_TEAM:
        raise ValueError(
            f"Invalid category '{category}'. Allowed categories: {', '.join(VALID_CATEGORIES)}."
        )
    if clean_prio not in VALID_PRIORITIES:
        raise ValueError(
            f"Invalid priority '{priority}'. Allowed priorities: {', '.join(VALID_PRIORITIES)}."
        )
    if not clean_team:
        raise ValueError("assigned_team cannot be empty.")

    return clean_cat, clean_prio, clean_team


def record_automation_log(
    db: Session,
    action: str,
    status: str,
    result: str,
    ticket_id: str | None = None,
) -> AutomationLog:
    """Persist an automation log entry and return it."""
    entry = AutomationLog(
        ticket_id=ticket_id,
        action=action,
        status=status,
        result=result,
        created_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def assign_ticket_with_approval(
    db: Session,
    ticket_id: str,
    category: str,
    priority: str,
    assigned_team: str,
    approved: bool,
    rationale: str | None = None,
) -> tuple[SupportTicket, AutomationLog]:
    """Execute or decline a support ticket assignment based on explicit human approval."""
    ticket = get_ticket_by_id(db, ticket_id)

    if not approved:
        log = AutomationLog(
            ticket_id=ticket.ticket_id,
            action="ticket_assignment",
            status="declined",
            result=(
                f"Human reviewer declined proposed routing "
                f"(category='{category}', priority='{priority}', team='{assigned_team}'). "
                f"Ticket kept unchanged with status='{ticket.status}'."
            ),
            created_at=datetime.now(timezone.utc),
        )
        db.add(log)
        db.commit()
        db.refresh(ticket)
        db.refresh(log)
        return ticket, log

    clean_cat, clean_prio, clean_team = validate_assignment_args(
        category=category,
        priority=priority,
        assigned_team=assigned_team,
    )

    ticket.category = clean_cat
    ticket.priority = clean_prio
    ticket.assigned_team = clean_team
    ticket.status = "assigned"

    rationale_note = f" Rationale: {rationale}" if rationale else ""
    log = AutomationLog(
        ticket_id=ticket.ticket_id,
        action="ticket_assignment",
        status="executed",
        result=(
            f"Approved and assigned ticket {ticket.ticket_id} -> "
            f"category='{clean_cat}', priority='{clean_prio}', team='{clean_team}'.{rationale_note}"
        ),
        created_at=datetime.now(timezone.utc),
    )
    db.add(log)
    db.commit()
    db.refresh(ticket)
    db.refresh(log)
    return ticket, log


def compute_automation_metrics(db: Session) -> dict[str, object]:
    """Return execution counts and ticket status breakdown from SQLite."""
    tickets = list(db.scalars(select(SupportTicket)).all())
    logs = list(db.scalars(select(AutomationLog).order_by(AutomationLog.id.desc())).all())

    status_counts: dict[str, int] = {}
    for t in tickets:
        status_counts[t.status] = status_counts.get(t.status, 0) + 1

    log_status_counts: dict[str, int] = {}
    for entry in logs:
        log_status_counts[entry.status] = log_status_counts.get(entry.status, 0) + 1

    return {
        "total_tickets": len(tickets),
        "open_tickets": status_counts.get("open", 0),
        "assigned_tickets": status_counts.get("assigned", 0),
        "resolved_tickets": status_counts.get("resolved", 0),
        "total_automation_logs": len(logs),
        "executed_count": log_status_counts.get("executed", 0),
        "declined_count": log_status_counts.get("declined", 0),
        "proposed_count": log_status_counts.get("proposed", 0),
        "approved_recommendations_count": log_status_counts.get("approved", 0),
    }

