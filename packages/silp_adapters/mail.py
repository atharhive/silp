"""Mail adapters. FileMail is the sandbox adapter: each email is one JSON file named by its key."""

import asyncio
import json
import os
import uuid
from dataclasses import asdict
from pathlib import Path

from silp_core.skills import Mail


class FileMail:
    """Writes emails into a directory. Idempotent and crash-safe across processes.

    The email is written to a temp file and hard-linked to `<key>.json`. Linking fails if the
    name exists, so the first writer wins and a retry after a crash is a no-op. The email
    either exists completely or not at all.
    """

    def __init__(self, directory: Path) -> None:
        self._dir = directory
        self._dir.mkdir(parents=True, exist_ok=True)

    async def send(self, mail: Mail, idempotency_key: str) -> bool:
        """Return True if written now, False if `idempotency_key` was already sent."""
        return await asyncio.to_thread(self._send_blocking, mail, idempotency_key)

    def sent(self) -> list[dict[str, str]]:
        """All emails written so far, oldest name first (for tests and the demo)."""
        return [json.loads(p.read_text("utf-8")) for p in sorted(self._dir.glob("*.json"))]

    def _send_blocking(self, mail: Mail, key: str) -> bool:
        final = self._dir / f"{key}.json"
        tmp = self._dir / f".tmp-{uuid.uuid4().hex}"
        tmp.write_text(json.dumps({**asdict(mail), "idempotency_key": key}), encoding="utf-8")
        try:
            os.link(tmp, final)
        except FileExistsError:
            return False
        finally:
            tmp.unlink(missing_ok=True)
        return True
