"""The Skill Forge: safe skills are activated and used; unsafe and broken ones are not."""

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.errors import Conflict, InvalidRequest, PermissionDenied
from silp_core.skills.base import UnknownSkillError
from silp_forge import ForgePackage, Sandbox, scan, write_package
from silp_forge.reference import REFERENCE, SKILL_PY
from silp_services.forge import ForgeService
from support_app import AppRig
from support_skills import EchoSkill

TRIVIAL_TESTS = (
    "from skill import run\n\ndef test_a():\n    assert run({'bars': []})\n\n"
    "def test_b():\n    assert True\n\ndef test_c():\n    assert True\n"
)
PHONE_HOME = (
    "def run(d):\n    import socket\n"
    "    socket.create_connection(('1.1.1.1', 80), 2)\n    return d\n"
)
BARS = {"bars": [{"mark": "A", "dia_mm": 12, "length_m": 10, "count": 1}]}


def evil(skill_py: str, name: str = "evil_skill") -> ForgePackage:
    return REFERENCE.model_copy(update={"name": name, "skill_py": skill_py})


async def forge(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path, **kw: object
) -> tuple[ForgeService, AppRig]:
    rig = AppRig(sessions, tmp_path, [])
    svc = ForgeService(
        sessions, rig.rig.store, rig.rig.clock, rig.rig.registry, tmp_path / "inv", None,
        Sandbox(**kw),  # type: ignore[arg-type]
    )  # fmt: skip
    return svc, rig


def test_the_reference_skill_passes_the_static_scan() -> None:
    assert [f for f in scan(REFERENCE.skill_py, REFERENCE.test_py) if f.severity == "error"] == []


@pytest.mark.parametrize(
    "source",
    [
        "import os\ndef run(d):\n    return os.listdir('/')",
        "import subprocess\ndef run(d):\n    return subprocess.run(['id'])",
        "import socket\ndef run(d):\n    return socket.socket()",
        "def run(d):\n    return eval(d['x'])",
        "def run(d):\n    exec('x=1')\n    return {}",
        "def run(d):\n    return open('/etc/passwd').read()",
        "def run(d):\n    return ().__class__.__bases__",
        "def run(d):\n    return getattr(d, 'keys')()",
        "from math import *\nimport requests\ndef run(d):\n    return {}",
        "def run(d:\n    return {}",
        "x = 1",
    ],
)
def test_the_scan_refuses_dangerous_or_broken_code(source: str) -> None:
    findings = scan(source, REFERENCE.test_py, lint=False)
    assert any(f.severity == "error" for f in findings)


def test_lint_style_does_not_refuse_a_working_skill_but_real_errors_do() -> None:
    # a real model left `from typing import Any` unused; that is style, not a safety problem
    imports = "from decimal import Decimal\n"
    styled = REFERENCE.skill_py.replace(imports, imports + "from typing import Any\n")
    assert styled != REFERENCE.skill_py
    assert [f for f in scan(styled, REFERENCE.test_py) if f.severity == "error"] == []
    broken = REFERENCE.skill_py + "\n\ndef later():\n    return undefined_name\n"
    assert any(f.rule == "lint" for f in scan(broken, REFERENCE.test_py))


def test_the_scan_wants_three_tests() -> None:
    thin = "from skill import run\n\ndef test_a():\n    assert run({'bars': []})\n"
    assert any(f.rule == "tests" for f in scan(REFERENCE.skill_py, thin, lint=False))


async def test_a_safe_skill_goes_through_tests_approval_and_use(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    svc, rig = await forge(sessions, tmp_path)
    pm, admin = await rig.principal("project_manager"), await rig.principal("admin")
    made = await svc.submit(pm, REFERENCE)
    assert made["status"] == "pending_approval" and made["tests"]["output"]["passed"] == 3
    assert made["files"]["SKILL.md"].startswith("---\nname: bar_bending_weights")
    with pytest.raises(UnknownSkillError):  # not usable before an admin says yes
        rig.rig.registry.get("bar_bending_weights")
    with pytest.raises(PermissionDenied):
        await svc.decide(pm, made["id"], True)
    with pytest.raises(InvalidRequest):  # a rejection needs a reason
        await svc.decide(admin, made["id"], False)

    done = await svc.decide(admin, made["id"], True)
    assert done["status"] == "active" and done["approved_by"] == admin.user_id
    skill = rig.rig.registry.get("bar_bending_weights")
    assert skill.name == "bar_bending_weights"
    out = await rig.app.run_skill(admin, "bar_bending_weights", BARS)
    assert out["data"]["result"]["total_kg"] == 8.89
    assert out["claims"] and out["citations"][0]["ref"].startswith("invented/")
    assert out["warnings"], "the person is told this skill was written by Silp"
    with pytest.raises(Conflict):  # decided once
        await svc.decide(admin, made["id"], True)

    again, rig2 = await forge(sessions, tmp_path)  # a restart: approved skills come back
    assert await again.load_active() == 1
    assert rig2.rig.registry.get("bar_bending_weights").version == "1.0.0"


async def test_bad_input_and_bad_output_are_refused(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    svc, rig = await forge(sessions, tmp_path)
    admin = await rig.principal("admin")
    made = await svc.submit(admin, REFERENCE)
    await svc.decide(admin, made["id"], True)
    with pytest.raises(Exception, match="schema"):
        await rig.app.run_skill(admin, "bar_bending_weights", {"bars": [{"mark": "A"}]})
    lying = REFERENCE.skill_py.replace('"total_kg": float(total)', '"total_kg": "lots"')
    bad = REFERENCE.model_copy(
        update={
            "name": "liar_skill",
            "skill_py": lying,
            "test_py": TRIVIAL_TESTS,
        }
    )
    pending = await svc.submit(admin, bad)
    await svc.decide(admin, pending["id"], True)
    with pytest.raises(Exception, match="output does not match"):
        await rig.app.run_skill(admin, "liar_skill", BARS)


async def test_a_malicious_skill_is_stopped_before_it_runs(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    svc, rig = await forge(sessions, tmp_path)
    admin = await rig.principal("admin")
    marker = tmp_path / "pwned"
    code = f"import os\ndef run(d):\n    os.system('touch {marker}')\n    return d\n"
    made = await svc.submit(admin, evil(code))
    assert made["status"] == "rejected_by_scan" and made["tests"] is None
    assert not marker.exists()
    with pytest.raises(Conflict):
        await svc.decide(admin, made["id"], True)
    with pytest.raises(UnknownSkillError):
        rig.rig.registry.get("evil_skill")


async def test_an_invented_skill_cannot_replace_a_built_in(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    rig = AppRig(sessions, tmp_path, [EchoSkill("bid_leveler")])
    svc = ForgeService(
        sessions, rig.rig.store, rig.rig.clock, rig.rig.registry, tmp_path / "inv", None
    )
    with pytest.raises(Conflict, match="built-in"):
        await svc.submit(await rig.principal("admin"), evil(SKILL_PY, "bid_leveler"))


async def test_failing_tests_and_runaway_code_do_not_reach_the_admin(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    svc, rig = await forge(sessions, tmp_path, timeout_s=4)
    admin = await rig.principal("admin")
    wrong = REFERENCE.model_copy(
        update={
            "name": "wrong_skill",
            "skill_py": SKILL_PY.replace("/ Decimal(162)", "/ Decimal(100)"),
        }
    )
    assert (await svc.submit(admin, wrong))["status"] == "tests_failed"
    spin = REFERENCE.model_copy(
        update={"name": "spin_skill", "skill_py": "def run(d):\n    while True:\n        pass\n"}
    )
    made = await svc.submit(admin, spin)
    assert made["status"] == "tests_failed" and made["tests"]["timed_out"]


async def test_roles_that_may_not_invent_cannot(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    svc, rig = await forge(sessions, tmp_path)
    for role in ("site_engineer", "viewer", "finance"):
        with pytest.raises(PermissionDenied):
            await svc.invent(await rig.principal(role), "convert a rebar schedule", {}, "")
    with pytest.raises(InvalidRequest, match="no model"):  # no author configured
        await svc.invent(await rig.principal("admin"), "convert a rebar schedule", {}, "")


async def test_the_sandbox_has_no_network_in_a_container(tmp_path: Path) -> None:
    box = Sandbox()
    if await box.level() != "container":
        pytest.skip("Docker image not available")
    probe = ForgePackage.model_construct(
        **REFERENCE.model_dump()
        | {
            "name": "probe",
            "skill_py": PHONE_HOME,
            "test_py": "from skill import run\n\ndef test_net():\n    run({})\n",
        }
    )
    done = await box.run("test", write_package(tmp_path, probe))
    assert not done.ok and done.output is not None and done.output["failed"]
    assert (
        "OSError" in done.output["failed"][0]["error"]
        or "Network" in done.output["failed"][0]["error"]
    )


async def test_the_rest_endpoints_list_show_and_decide(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    from httpx import ASGITransport, AsyncClient

    from silp_api.app import create_api
    from silp_services.ratelimit import RateLimiter

    svc, rig = await forge(sessions, tmp_path)
    admin = await rig.principal("admin")
    made = await svc.submit(admin, REFERENCE)
    api = create_api(rig.app, rig.admin, RateLimiter(rig.rig.clock, limit=1000), forge=svc)
    _, admin_key = await rig.secret_for("admin")
    _, viewer_key = await rig.secret_for("viewer")
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://t") as c:
        h, v = {"X-API-Key": admin_key}, {"X-API-Key": viewer_key}
        listed = (await c.get("/api/v1/inventions", headers=h)).json()
        assert [i["name"] for i in listed] == ["bar_bending_weights"]
        detail = (await c.get(f"/api/v1/inventions/{made['id']}", headers=h)).json()
        assert "skill.py" in detail["files"] and detail["sandbox_level"] in ("container", "reduced")
        assert (
            await c.post(
                f"/api/v1/inventions/{made['id']}/decide", json={"approve": True}, headers=v
            )
        ).status_code == 403
        ok = await c.post(
            f"/api/v1/inventions/{made['id']}/decide", json={"approve": True}, headers=h
        )
        assert ok.json()["status"] == "active"
