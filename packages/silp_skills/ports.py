"""What skills need from the outside world, as protocols. Adapters implement these."""

from typing import Protocol

from silp_adapters.artifacts import Artifact


class ArtifactPort(Protocol):
    """Stores and fetches files by document id."""

    async def put(self, name: str, data: bytes, mime: str = ...) -> str:
        """Store bytes; return the new document id."""
        ...

    async def get(self, doc_id: str) -> Artifact:
        """Fetch a stored file."""
        ...
