"""What skills need from the outside world, as protocols. Adapters implement these."""

from dataclasses import dataclass
from typing import Protocol

from silp_core.events.types import StoredEvent


@dataclass(frozen=True)
class Artifact:
    """A stored file."""

    id: str
    name: str
    mime: str
    data: bytes


class ArtifactPort(Protocol):
    """Stores and fetches files by document id."""

    async def put(self, name: str, data: bytes, mime: str = ...) -> str:
        """Store bytes; return the new document id."""
        ...

    async def get(self, doc_id: str) -> Artifact:
        """Fetch a stored file."""
        ...


@dataclass(frozen=True)
class RegistryVendor:
    """A vendor from the project's own registry (sample vendors in sandbox mode)."""

    id: str
    name: str
    city: str
    categories: tuple[str, ...]
    website: str | None
    email: str | None
    gstin: str | None
    established: int | None
    evidence: str
    is_sample: bool = False


class VendorRegistry(Protocol):
    """Vendors Silp already knows about."""

    async def find(self, category: str, city: str | None = None) -> list[RegistryVendor]:
        """Vendors that supply `category`, same-city ones first."""
        ...


class VendorHistory(Protocol):
    """Whether a vendor has been used on this project before (a first PO needs a PM)."""

    async def has_history(self, vendor_id: str) -> bool:
        """True only when the vendor is known; unknown means first-time."""
        ...


class EventReader(Protocol):
    """Reads a job's events (the event store implements this)."""

    async def read(
        self, *, job_id: str | None = None, after_seq: int = 0, limit: int | None = None
    ) -> list[StoredEvent]:
        """Events in order."""
        ...
