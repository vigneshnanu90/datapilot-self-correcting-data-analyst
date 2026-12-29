"""Database tables. Every record belongs to one browser session."""
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
                        MetaData, Numeric, String, Text, UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = "'planner','coder','executor','reviewer'"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s", "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_N_name)s",
        "pk": "pk_%(table_name)s"})
    type_annotation_map = {datetime: DateTime(timezone=True), dict: JSONB, uuid.UUID: UUID(as_uuid=True)}


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(index=True)


class Dataset(Base):
    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("id", "session_id"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    original_name: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    row_count: Mapped[int] = mapped_column(Integer)
    column_profile: Mapped[dict]
    storage_key: Mapped[str] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        UniqueConstraint("id", "session_id"), UniqueConstraint("session_id", "client_key"),
        ForeignKeyConstraint(["dataset_id", "session_id"], ["datasets.id", "datasets.session_id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["parent_run_id", "session_id"], ["runs.id", "runs.session_id"], ondelete="CASCADE"),
        CheckConstraint("status in ('queued','running','approved','failed')", name="status"),
        CheckConstraint("message_count between 0 and 12", name="message_count"),
        CheckConstraint("accepted_at is null or status = 'approved'", name="accepted"),
        CheckConstraint("(failure_code is not null) = (status = 'failed')", name="failure"),
        Index("uq_runs_active_session", "session_id", unique=True, postgresql_where=text("status in ('queued','running')")),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[uuid.UUID]
    parent_run_id: Mapped[uuid.UUID | None]
    client_key: Mapped[uuid.UUID]
    question: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(10), default="queued", server_default="queued")
    failure_code: Mapped[str | None] = mapped_column(String(40))
    failure_message: Mapped[str | None] = mapped_column(String(600))
    message_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    spec: Mapped[dict | None]
    headline: Mapped[str | None] = mapped_column(String(300))
    answer: Mapped[str | None] = mapped_column(Text)
    suggested_question: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    accepted_at: Mapped[datetime | None]


class AgentMessage(Base):
    __tablename__ = "agent_messages"
    __table_args__ = (CheckConstraint("seq between 1 and 12", name="seq"), CheckConstraint(f"role in ({ROLES})", name="role"))
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    role: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(20))
    attempt: Mapped[int] = mapped_column(Integer)
    summary: Mapped[str] = mapped_column(String(600))
    content: Mapped[dict]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RunEvent(Base):
    __tablename__ = "run_events"
    __table_args__ = (
        CheckConstraint("type in ('start','handoff','error','rejected','approved','failed')", name="type"),
        Index("uq_run_events_terminal", "run_id", unique=True, postgresql_where=text("type in ('approved','failed')")),
    )
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    type: Mapped[str] = mapped_column(String(10))
    payload: Mapped[dict]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Artifact(Base):
    __tablename__ = "artifacts"
    __table_args__ = (UniqueConstraint("run_id", "name"), CheckConstraint("kind in ('chart','script')", name="kind"))
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(10))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str] = mapped_column(String(300), unique=True)


class ModelCall(Base):
    """Spending ledger. It outlives runs, so the cumulative limit cannot be reset by deleting data."""
    __tablename__ = "model_calls"
    __table_args__ = (CheckConstraint("status in ('reserved','settled','uncertain')", name="status"),
                      CheckConstraint("reserved_usd >= 0 and (actual_usd is null or actual_usd >= 0)", name="amounts"))
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), index=True)
    role: Mapped[str] = mapped_column(String(10))
    model: Mapped[str] = mapped_column(String(100))
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    actual_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="reserved")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
