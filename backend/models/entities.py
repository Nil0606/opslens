"""SQLAlchemy persistence models matching the OpsLens data plan."""

from datetime import datetime, timezone
from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.session import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Employee(Base):
    """Synthetic employee identity with optional hourly cost."""

    __tablename__ = "employees"

    employee_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    hourly_cost: Mapped[float | None] = mapped_column(Float, nullable=True)

    activities: Mapped[list["WorkActivity"]] = relationship(
        back_populates="employee",
        cascade="all, delete-orphan",
    )


class WorkActivity(Base):
    """Recorded work activity used for workflow analytics and cost estimation."""

    __tablename__ = "work_activities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("employees.employee_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    duration_minutes: Mapped[float] = mapped_column(Float, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(64), nullable=False)

    employee: Mapped["Employee"] = relationship(back_populates="activities")


class SupportTicket(Base):
    """Support ticket stored in the local support-system simulator."""

    __tablename__ = "support_tickets"

    ticket_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    priority: Mapped[str | None] = mapped_column(String(32), nullable=True)
    assigned_team: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utc_now)

    logs: Mapped[list["AutomationLog"]] = relationship(back_populates="ticket")


class AutomationLog(Base):
    """Audit log of proposed, declined, and executed automation actions."""

    __tablename__ = "automation_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("support_tickets.ticket_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utc_now)

    ticket: Mapped["SupportTicket | None"] = relationship(back_populates="logs")

