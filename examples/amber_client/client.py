"""What an external agent does with Silp: start a job, watch it, request the PO, report.

Amber has the `service` role. It can plan, read, compare and ask for things, but it can never
approve anything: `request_action` returns approval ids and a human has to decide them. This
client therefore waits for people instead of deciding for them.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from mcp import Client

TERMINAL = {"done", "failed", "cancelled"}


@dataclass
class AmberReport:
    """What the agent saw, for printing or asserting."""

    job_id: str
    status: str
    tools: list[str] = field(default_factory=list)
    recommendation: dict[str, Any] | None = None
    po_amount_inr: float | None = None
    approval_ids: list[str] = field(default_factory=list)
    answer: str = ""
    log: list[str] = field(default_factory=list)


class AmberError(Exception):
    """A tool call failed or the job did not get anywhere."""


async def call(client: Client, tool: str, args: dict[str, Any]) -> Any:
    """Call one Silp tool and return its structured result, or raise with Silp's own message."""
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AmberError(f"{tool}: {result.content[0].text}")  # type: ignore[union-attr]
    data = result.structured_content
    return data["result"] if data is not None and set(data) == {"result"} else data


def envelope_of(job: dict[str, Any], skill: str) -> dict[str, Any] | None:
    """The newest finished envelope a skill produced in this job."""
    done = [t["envelope"] for t in job["tasks"] if t["skill"] == skill and t["envelope"]]
    return done[-1] if done else None


async def run_job(
    client: Client,
    project_id: str,
    text: str,
    *,
    waiting_on_humans: Callable[[AmberReport], Awaitable[None]],
    request_po: bool = True,
    poll_seconds: float = 0.2,
    max_polls: int = 600,
) -> AmberReport:
    """Run one procurement job over MCP.

    `waiting_on_humans` is called whenever the job is blocked on a person (an approval, a plan
    to confirm, a question); it is where they act. Amber itself never decides anything.
    """
    tools = [t.name for t in (await client.list_tools()).tools]
    job = await call(client, "silp.start_job", {"project_id": project_id, "text": text})
    report = AmberReport(job_id=job["id"], status=job["status"], tools=tools)
    report.log.append(f"started job {job['id']}: {job['status']}, {len(job['tasks'])} tasks")
    requested = False
    for _ in range(max_polls):
        job = await call(client, "silp.get_job", {"job_id": job["id"]})
        report.status = job["status"]
        pending = [a for a in job["approvals"] if a["status"] == "pending"]
        report.approval_ids = [a["id"] for a in pending]
        if pending:
            report.log.append(f"waiting for {len(pending)} approval(s)")
            await waiting_on_humans(report)
        elif job["status"] in ("plan_review", "needs_human"):
            report.log.append(f"waiting for a person: job is {job['status']}")
            await waiting_on_humans(report)
        if request_po and not requested and envelope_of(job, "draft_po"):
            asked = await call(
                client, "silp.request_action", {"job_id": job["id"], "action": "issue_po"}
            )
            requested = True
            report.approval_ids = asked["approval_ids"]
            report.log.append(f"requested the PO; approvals {asked['approval_ids']}")
            await waiting_on_humans(report)
            continue
        finished = job["status"] in TERMINAL and (requested or not request_po)
        if finished:
            break
        await asyncio.sleep(poll_seconds)
    else:
        raise AmberError(f"job {job['id']} did not finish; last status {job['status']}")

    level, draft = envelope_of(job, "bid_leveler"), envelope_of(job, "draft_po")
    if level:
        report.recommendation = level["data"]["comparison"]["recommendation"]
    if draft:
        report.po_amount_inr = draft["data"]["amount_inr"]
    answer = await call(
        client, "silp.ask", {"job_id": job["id"], "question": "How is this job going?"}
    )
    report.answer = answer["data"].get("answer") or answer["data"].get("summary") or ""
    report.log.append(f"finished: {job['status']}")
    return report


def print_report(report: AmberReport) -> None:
    """Human-readable summary for the demo."""
    print(
        json.dumps({k: v for k, v in report.__dict__.items() if k != "log"}, indent=2, default=str)
    )
