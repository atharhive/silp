"""The demo seed runs the real pipeline on the sample files and stops at the PO approval."""

from pathlib import Path

import pytest
from sqlalchemy import select
from test_runtime import ROOT, runtime

from silp_db.models import Approval, Document, Task
from silp_services.demo import seed_demo


async def test_the_demo_runs_the_pipeline_without_a_model_and_waits_for_the_po_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)  # the seed reads data/samples relative to the repository
    rt = await runtime(tmp_path)
    try:
        assert rt.model_ready is False  # nothing here may call a model
        out = await seed_demo(rt)
        admin = await rt.app.auth.authenticate(out["admin_key"])
        job = await rt.app.get_job(admin, out["job_id"])
        status = {t["skill"]: t["status"] for t in job["tasks"]}
        assert status["bid_leveler"] == "done" and status["draft_po"] == "done"
        assert status["issue_po"] == "awaiting_approval"  # a person has to approve the order
        async with rt.sessions() as s:
            pending = (await s.scalars(select(Approval).where(Approval.status == "pending"))).all()
            assert {a.action for a in pending} == {"issue_po"}
            assert (await s.scalars(select(Task).where(Task.status == "failed"))).first() is None
        async with rt.sessions() as s:
            assert len((await s.scalars(select(Document))).all()) == 4  # the BOQ and three quotes
        assert len(list(rt.settings.outbox_dir.rglob("*"))) >= 3  # the RFQ mails went to the outbox
        assert [i["status"] for i in await rt.forge.list(admin)] == ["pending_approval"]
        with pytest.raises(RuntimeError, match="already there"):
            await seed_demo(rt)
    finally:
        await rt.aclose()
