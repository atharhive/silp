"""A SilpApp over a temp database with a fake planner, for interface tests."""

from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_adapters.artifacts import LocalArtifactStore
from silp_api import create_api
from silp_core.executor import ApprovalService
from silp_core.planner import PlanDraft, Planner, PlanningService
from silp_core.policy import PolicyEngine, Role, load_policy
from silp_core.skills import Skill
from silp_services.admin import AdminService
from silp_services.app import SilpApp
from silp_services.auth import Authenticator, Principal
from silp_services.console import ConsoleService
from silp_services.ratelimit import RateLimiter
from support_llm import FakeStructuredLLM
from support_rig import POLICY, Rig


class AppRig:
    """The app plus the executor rig it shares a database and clock with."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        tmp_path: Path,
        skills: list[Skill],
        plans: list[PlanDraft] | None = None,
    ) -> None:
        self.rig = Rig(sessions, tmp_path, skills)
        self.llm = FakeStructuredLLM(list(plans or []))
        policy = PolicyEngine(load_policy(POLICY))
        self.auth = Authenticator(sessions, self.rig.clock)
        self.app = SilpApp(
            sessions=sessions,
            store=self.rig.store,
            clock=self.rig.clock,
            policy=policy,
            planning=PlanningService(
                Planner(self.llm, self.rig.registry, self.rig.clock),
                self.rig.store,
                sessions,
                self.rig.clock,
            ),
            approvals=ApprovalService(self.rig.store, sessions, policy, self.rig.clock),
            artifacts=LocalArtifactStore(tmp_path / "art"),
            skills=self.rig.registry,
            auth=self.auth,
        )

    async def principal(
        self, role: Role, *, scope: tuple[str, ...] = (), name: str | None = None
    ) -> Principal:
        _, secret = await self.auth.create_api_key(name or role, role, project_scope=scope)
        return await self.auth.authenticate(secret)

    async def secret_for(self, role: Role) -> tuple[str, str]:
        key_id, secret = await self.auth.create_api_key(role, role)
        return key_id, secret

    @property
    def console(self) -> ConsoleService:
        return ConsoleService(self.app)

    @property
    def admin(self) -> AdminService:
        return AdminService(self.rig.sessions, self.rig.clock, self.app.policy, self.auth)

    def client(self, rate_limit: int = 1000) -> AsyncClient:
        """An HTTP client talking to the real FastAPI app in-process."""
        api = create_api(self.app, self.admin, RateLimiter(self.rig.clock, limit=rate_limit))
        return AsyncClient(
            transport=ASGITransport(app=api, raise_app_exceptions=False),
            base_url="http://silp.test",
        )
