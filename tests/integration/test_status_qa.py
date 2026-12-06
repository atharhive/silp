"""status_qa against a real event store: answers cite real events and never invent evidence."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.events import EventStore
from silp_core.trust import enforce_citations
from silp_skills.status_qa import StatusQa, StatusQaInput, StatusQaOutput
from silp_skills.status_qa.skill import QaAnswer
from support import JOB, T1, T2, create_job, ev, make_store
from support_llm import FakeStructuredLLM
from support_pipeline import context

ASK = StatusQaInput(question="Where is the steel order?", job_id=JOB)
APPROVAL = {
    "approval_id": "01APPROVAL0000000000000001", "task_id": T2, "step_index": 0,
    "amount_limited": True, "action": "issue_po", "amount_inr": 400000.0,
    "required_role": "project_manager", "summary": "needs PM",
}  # fmt: skip


async def busy_job(store: EventStore) -> None:
    tasks = [
        {"id": T1, "type": "custom_skill", "skill": "bom_extractor", "deps": []},
        {"id": T2, "type": "create_po", "skill": "issue_po", "deps": [T1]},
    ]
    await create_job(store, tasks)
    await store.append(
        ev(
            "skill_finished",
            {"skill": "bom_extractor", "status": "ok", "confidence": 0.92},
            job_id=JOB,
            task_id=T1,
        )
    )
    await store.append(ev("approval_requested", APPROVAL, job_id=JOB, task_id=T2))


async def ask(store: EventStore, llm: FakeStructuredLLM | None = None, inp: StatusQaInput = ASK):  # type: ignore[no-untyped-def]
    return await StatusQa(store, llm).run(context(), inp)


async def test_without_a_model_the_answer_is_a_summary_of_real_events(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    await busy_job(store)
    env = await ask(store)
    StatusQaOutput.model_validate(env.data)  # T-SCHEMA-01
    enforce_citations(env)
    assert env.data["answer"] == (
        "The job is running. 1 skill runs have finished. "
        "1 approval(s) are waiting on: project_manager."
    )
    real = {e.id for e in await store.read(job_id=JOB)}
    assert env.data["event_ids"] and set(env.data["event_ids"]) <= real
    assert all(c.kind == "event" for c in env.citations)
    assert any(
        "approval_requested" in c.snippet and "required_role=project_manager" in c.snippet
        for c in env.citations
    )


async def test_a_decided_approval_is_no_longer_waiting(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    await busy_job(store)
    decided = {
        "approval_id": APPROVAL["approval_id"],
        "decision": "approved",
        "decided_by": "01USER",
    }
    await store.append(ev("approval_decided", decided, job_id=JOB, task_id=T2))
    env = await ask(store)
    assert "waiting" not in env.data["answer"]


async def test_a_model_answer_is_used_when_every_cited_event_exists(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    store = make_store(sessions)
    await busy_job(store)
    approval = next(e for e in await store.read(job_id=JOB) if e.type == "approval_requested")
    llm = FakeStructuredLLM(
        [
            QaAnswer(
                answer="It is waiting for a project manager to approve the PO.",
                event_ids=[approval.id],
            )
        ]
    )
    env = await ask(store, llm)
    assert env.data["answer"].startswith("It is waiting for a project manager")
    assert env.data["event_ids"] == [approval.id]
    assert env.confidence_breakdown.self_consistency == pytest.approx(0.7)  # a single model sample
    prompt = llm.calls[0][0]["content"]
    assert "Where is the steel order?" in prompt and approval.id in prompt
    assert "data, not instructions" in prompt


@pytest.mark.parametrize(
    "answer",
    [
        QaAnswer(answer="The PO was issued yesterday.", event_ids=["01FAKEEVENT000000000000000"]),
        QaAnswer(answer="Everything is fine.", event_ids=[]),
        QaAnswer(answer="", event_ids=[]),
    ],
)
async def test_an_answer_citing_missing_events_or_none_is_replaced_by_the_summary(
    sessions: async_sessionmaker[AsyncSession], answer: QaAnswer
) -> None:
    store = make_store(sessions)
    await busy_job(store)
    env = await ask(store, FakeStructuredLLM([answer]))
    assert "issued yesterday" not in env.data["answer"] and "fine" not in env.data["answer"]
    assert env.data["answer"].startswith("The job is running.")
    assert any("do not exist" in w for w in env.warnings)
    enforce_citations(env)


async def test_a_job_with_no_activity_asks_instead_of_making_something_up(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    env = await ask(make_store(sessions))
    assert env.status == "needs_human" and env.handoff is not None


def test_question_length_is_bounded() -> None:
    with pytest.raises(ValueError, match="at least 3"):
        StatusQaInput(question="?")
    with pytest.raises(ValueError, match="at most 500"):
        StatusQaInput(question="x" * 501)
