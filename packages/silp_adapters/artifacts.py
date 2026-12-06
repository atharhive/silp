"""Artifact storage: uploaded documents and generated files, addressed by document id."""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

from ulid import ULID

from silp_core.errors import SilpError


class ArtifactNotFound(SilpError):
    """No stored artifact has this id."""


@dataclass(frozen=True)
class Artifact:
    """A stored file."""

    id: str
    name: str
    mime: str
    data: bytes


class LocalArtifactStore:
    """Files in a directory: `<id>.bin` holds the bytes, `<id>.json` the name and type."""

    def __init__(self, directory: Path) -> None:
        self._dir = directory
        self._dir.mkdir(parents=True, exist_ok=True)

    async def put(self, name: str, data: bytes, mime: str = "application/octet-stream") -> str:
        """Store bytes and return the new document id."""
        doc_id = str(ULID())
        await asyncio.to_thread(self._write, doc_id, name, data, mime)
        return doc_id

    async def get(self, doc_id: str) -> Artifact:
        """Fetch by id, or raise ArtifactNotFound."""
        return await asyncio.to_thread(self._read, doc_id)

    def _write(self, doc_id: str, name: str, data: bytes, mime: str) -> None:
        (self._dir / f"{doc_id}.bin").write_bytes(data)
        meta = {"name": Path(name).name, "mime": mime}
        (self._dir / f"{doc_id}.json").write_text(json.dumps(meta), encoding="utf-8")

    def _read(self, doc_id: str) -> Artifact:
        if not doc_id.isalnum():  # ids are ULIDs; anything else could be a path trick
            raise ArtifactNotFound(doc_id)
        try:
            meta = json.loads((self._dir / f"{doc_id}.json").read_text("utf-8"))
            return Artifact(
                doc_id, meta["name"], meta["mime"], (self._dir / f"{doc_id}.bin").read_bytes()
            )
        except FileNotFoundError:
            raise ArtifactNotFound(doc_id) from None
