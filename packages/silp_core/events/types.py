"""Plain data types for events passed in and out of the store."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class NewEvent:
    """An event to append. `trace_id` ties it to one request or agent run (FR-07)."""

    type: str
    actor: str
    trace_id: str
    payload: dict[str, Any] = field(default_factory=dict)
    job_id: str | None = None
    task_id: str | None = None


@dataclass(frozen=True)
class StoredEvent:
    """An event as persisted, with its global order (`seq`) and both timestamps."""

    seq: int
    id: str
    type: str
    actor: str
    trace_id: str
    payload: dict[str, Any]
    job_id: str | None
    task_id: str | None
    ts_sim: datetime
    ts_wall: datetime
