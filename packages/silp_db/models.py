"""SQLAlchemy tables from PRD section 9. `events` is append-only; the rest are projections."""

from datetime import UTC, datetime
from typing import Any, ClassVar

from sqlalchemy import (
    DDL,
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    event,
)
from sqlalchemy.dialects import sqlite
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from ulid import ULID


def new_id() -> str:
    """A new ULID string, sortable by creation time."""
    return str(ULID())


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes; SQLite drops tzinfo so it is restored on read."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime refused; use timezone-aware UTC")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    """Declarative base for all Silp tables."""

    type_annotation_map: ClassVar[dict[Any, Any]] = {
        dict[str, Any]: JSON,
        list[Any]: JSON,
        datetime: UTCDateTime,
    }


class TimestampMixin:
    """created_at / updated_at, set by the repository layer from the Clock, not by the DB."""

    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)


def _pk() -> Mapped[str]:
    return mapped_column(String(26), primary_key=True, default=new_id)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[str] = _pk()
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    role: Mapped[str] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    id: Mapped[str] = _pk()
    name: Mapped[str] = mapped_column(String(200))
    location: Mapped[str] = mapped_column(String(200))
    start_date: Mapped[datetime | None] = mapped_column(UTCDateTime)
    settings_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class ProjectMember(TimestampMixin, Base):
    __tablename__ = "project_members"
    id: Mapped[str] = _pk()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    role_override: Mapped[str | None] = mapped_column(String(32))


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    id: Mapped[str] = _pk()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    requester_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    channel: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))
    plan_version: Mapped[int] = mapped_column(Integer, default=0)


class Task(TimestampMixin, Base):
    __tablename__ = "tasks"
    id: Mapped[str] = _pk()
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    type: Mapped[str] = mapped_column(String(64))
    skill: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32))
    deps_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    input_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    output_envelope_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    wake_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Event(Base):
    """Append-only log. `seq` is the global order; rows are never updated or deleted."""

    __tablename__ = "events"
    __table_args__ = (Index("ix_events_job_seq", "job_id", "seq"),)
    seq: Mapped[int] = mapped_column(
        BigInteger().with_variant(sqlite.INTEGER(), "sqlite"), primary_key=True, autoincrement=True
    )
    id: Mapped[str] = mapped_column(String(26), unique=True, default=new_id)
    job_id: Mapped[str | None] = mapped_column(String(26))
    task_id: Mapped[str | None] = mapped_column(String(26))
    type: Mapped[str] = mapped_column(String(64), index=True)
    actor: Mapped[str] = mapped_column(String(64))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    trace_id: Mapped[str] = mapped_column(String(26), index=True)
    ts_sim: Mapped[datetime] = mapped_column(UTCDateTime)
    ts_wall: Mapped[datetime] = mapped_column(UTCDateTime)


class Checkpoint(Base):
    __tablename__ = "checkpoints"
    job_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    last_event_seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    state_json: Mapped[dict[str, Any]] = mapped_column(JSON)


class Approval(TimestampMixin, Base):
    __tablename__ = "approvals"
    id: Mapped[str] = _pk()
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"))
    step_index: Mapped[int] = mapped_column(Integer, default=0)
    amount_limited: Mapped[bool] = mapped_column(Boolean, default=False)
    action: Mapped[str] = mapped_column(String(64))
    amount_inr: Mapped[float | None] = mapped_column(Float)
    required_role: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32))
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    channel: Mapped[str | None] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(Text)


class Handoff(TimestampMixin, Base):
    __tablename__ = "handoffs"
    id: Mapped[str] = _pk()
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"))
    question: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))
    answer: Mapped[str | None] = mapped_column(Text)


class Vendor(TimestampMixin, Base):
    __tablename__ = "vendors"
    id: Mapped[str] = _pk()
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100))
    categories_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    website: Mapped[str | None] = mapped_column(String(500))
    source_citations_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)


class Document(TimestampMixin, Base):
    __tablename__ = "documents"
    id: Mapped[str] = _pk()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    kind: Mapped[str] = mapped_column(String(32))
    filename: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    path: Mapped[str] = mapped_column(String(500))
    uploaded_by: Mapped[str] = mapped_column(ForeignKey("users.id"))


class Artifact(TimestampMixin, Base):
    __tablename__ = "artifacts"
    id: Mapped[str] = _pk()
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"))
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"))
    kind: Mapped[str] = mapped_column(String(32))
    path: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)


class Quote(TimestampMixin, Base):
    __tablename__ = "quotes"
    id: Mapped[str] = _pk()
    rfq_id: Mapped[str] = mapped_column(String(26), index=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    source_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"))


class PurchaseOrder(TimestampMixin, Base):
    __tablename__ = "pos"
    id: Mapped[str] = _pk()
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"))
    amount_inr: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(32))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)


class Skill(TimestampMixin, Base):
    __tablename__ = "skills"
    id: Mapped[str] = _pk()
    name: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[str] = mapped_column(String(32))
    origin: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32))
    path: Mapped[str] = mapped_column(String(500))
    test_report_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class ModelCall(TimestampMixin, Base):
    __tablename__ = "model_calls"
    id: Mapped[str] = _pk()
    trace_id: Mapped[str] = mapped_column(String(26), index=True)
    job_id: Mapped[str | None] = mapped_column(String(26), index=True)
    task_id: Mapped[str | None] = mapped_column(String(26), index=True)
    model: Mapped[str] = mapped_column(String(200))
    provider: Mapped[str] = mapped_column(String(64))
    prompt_tokens: Mapped[int] = mapped_column(Integer)
    completion_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[float] = mapped_column(Float)
    cost_inr: Mapped[float] = mapped_column(Float)
    latency_ms: Mapped[int] = mapped_column(Integer)
    ok: Mapped[bool] = mapped_column(Boolean)


class ApiKey(TimestampMixin, Base):
    __tablename__ = "api_keys"
    id: Mapped[str] = _pk()
    name: Mapped[str] = mapped_column(String(100))
    hash: Mapped[str] = mapped_column(String(128), unique=True)
    role: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", name="fk_api_keys_user_id"))
    project_scope_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class LinkCode(TimestampMixin, Base):
    """A one-time code that links a Telegram account to a user (stored hashed)."""

    __tablename__ = "link_codes"
    id: Mapped[str] = _pk()
    code_hash: Mapped[str] = mapped_column(String(128), unique=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


# Append-only is enforced by the database, not by convention (ADR 0002).
EVENTS_IMMUTABLE_SQL = (
    "CREATE TRIGGER events_no_update BEFORE UPDATE ON events "
    "BEGIN SELECT RAISE(ABORT, 'events are append-only'); END",
    "CREATE TRIGGER events_no_delete BEFORE DELETE ON events "
    "BEGIN SELECT RAISE(ABORT, 'events are append-only'); END",
)
for _stmt in EVENTS_IMMUTABLE_SQL:
    _ddl = DDL(_stmt)  # type: ignore[no-untyped-call]
    event.listen(Event.__table__, "after_create", _ddl.execute_if(dialect="sqlite"))
