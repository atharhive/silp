"""Worker process for chaos tests: the real Executor against a shared SQLite file.

Env: DB_URL, OUTBOX, WORKER_ID, DEADLINE_SECONDS, CRASH_AT (before_send | after_send | empty).
Exits 0 when the job is done or failed, 3 on deadline. With CRASH_AT set, the skill kills the
whole process with SIGKILL at that point, like an OOM kill or a pulled plug.
"""

import asyncio
import os
import signal
import sys
import time
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import select

from envelope_factory import make_citation, make_envelope
from silp_adapters.mail import FileMail
from silp_core.clock import SystemClock
from silp_core.events import EventStore
from silp_core.executor import Executor, ExecutorConfig
from silp_core.policy import PolicyEngine, load_policy
from silp_core.skills import Mail, SkillContext, SkillRegistry
from silp_db.engine import create_engine, session_factory
from silp_db.models import Job
from silp_schemas import Claim, SilpEnvelope

ROOT = Path(__file__).resolve().parents[2]


class Payload(BaseModel):
    value: str = "x"


class SendRfq:
    name = "send_rfq"
    version = "1.0.0"
    description = "sends an RFQ email"
    input_model = Payload
    output_model = Payload
    irreversible = True
    approval_action = "send_rfq"
    allowed_tools: list[str] = []  # noqa: RUF012

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        crash_at = os.environ.get("CRASH_AT", "")
        if crash_at == "before_send":
            os.kill(os.getpid(), signal.SIGKILL)
        await ctx.mail.send(Mail("vendor@example.test", "RFQ", "40 MT TMT"), ctx.idempotency_key)
        if crash_at == "after_send":
            os.kill(os.getpid(), signal.SIGKILL)
        return make_envelope(
            skill=self.name,
            data={"value": "sent"},
            claims=[Claim(id="c1", path="$.value", text="sent", citation_ids=["s1"])],
            citations=[make_citation()],
        )


async def main() -> int:
    engine = create_engine(os.environ["DB_URL"])
    sessions = session_factory(engine)
    clock = SystemClock()
    store = EventStore(sessions, clock)
    registry = SkillRegistry()
    registry.register(SendRfq())
    executor = Executor(
        store=store,
        sessions=sessions,
        registry=registry,
        policy=PolicyEngine(load_policy(ROOT / "config/policies/default.yaml")),
        clock=clock,
        mail=FileMail(Path(os.environ["OUTBOX"])),
        worker_id=os.environ["WORKER_ID"],
        config=ExecutorConfig(lease_seconds=float(os.environ.get("LEASE_SECONDS", "2"))),
    )
    deadline = time.monotonic() + float(os.environ.get("DEADLINE_SECONDS", "20"))
    while time.monotonic() < deadline:
        await executor.tick()
        async with sessions() as session:
            statuses = (await session.scalars(select(Job.status))).all()
        if statuses and all(s in ("done", "failed") for s in statuses):
            await engine.dispose()
            return 0
        await asyncio.sleep(0.2)
    await engine.dispose()
    return 3


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
