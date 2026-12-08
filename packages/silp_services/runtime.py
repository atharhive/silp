"""Composition root: builds every part of Silp from settings, shared by all processes.

The API, MCP server, Telegram bot and worker each call `build_runtime`, so they see the same
database, policy, skills and clock. Nothing is read from the environment anywhere else.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from silp_adapters.artifacts import LocalArtifactStore
from silp_adapters.llm import (
    DbUsageRecorder,
    LLMClient,
    ModelRouter,
    OpenAICompatClient,
    load_models_config,
)
from silp_adapters.llm.google_client import GoogleGenAIClient
from silp_adapters.mail import FileMail
from silp_adapters.registry import YamlVendorRegistry
from silp_adapters.search import (
    BraveSearch,
    HttpPageFetcher,
    SearchProvider,
    SearxngSearch,
    TavilySearch,
)
from silp_adapters.vendor_history import StaticVendorHistory
from silp_core.clock import Clock, SimClock, SystemClock
from silp_core.errors import PermanentLLMError
from silp_core.events import EventStore
from silp_core.executor import ApprovalService, Executor, ExecutorConfig
from silp_core.llm import CallContext, Structured
from silp_core.planner import Planner, PlanningService
from silp_core.policy import PolicyEngine
from silp_db.engine import create_all, create_engine, session_factory
from silp_forge.author import LlmAuthor
from silp_services.admin import AdminService
from silp_services.app import SilpApp
from silp_services.auth import Authenticator
from silp_services.forge import ForgeService
from silp_services.ratelimit import RateLimiter
from silp_skills.config import load_skills_config
from silp_skills.registry import build_registry

SEARCH_PROVIDERS = ("registry", "tavily", "brave", "searxng")


@dataclass(frozen=True)
class Settings:
    """Everything configurable, read once from the environment."""

    db_url: str = "sqlite+aiosqlite:///var/silp.sqlite"
    artifact_dir: Path = Path("var/artifacts")
    outbox_dir: Path = Path("var/outbox")
    config_dir: Path = Path("config")
    policy_file: Path = Path("var/policy.yaml")  # approval limits edited in the app
    vendor_registry: Path = Path("data/samples/vendors/registry.yaml")
    forge_dir: Path = Path("var/invented")  # invented skill packages
    web_dir: Path | None = None  # the built Command Center (apps/web/dist), served at /app/
    model_profile: str = "cloud"
    sim_mode: bool = False
    sim_speed: float = 1.0
    public_register: bool = False  # explicitly enabled, read-only demo registration
    search_provider: str = "registry"
    rate_limit_per_minute: int = 120
    allowed_hosts: tuple[str, ...] = ()  # public host names the MCP endpoint answers to
    secrets: Mapping[str, str] | None = None  # API keys by env var name, never logged

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        """Read settings from `env` (default: the process environment)."""
        e = os.environ if env is None else env
        defaults = cls()
        return cls(
            db_url=e.get("SILP_DB_URL", defaults.db_url),
            artifact_dir=Path(e.get("SILP_ARTIFACT_DIR", str(defaults.artifact_dir))),
            outbox_dir=Path(e.get("SILP_OUTBOX_DIR", str(defaults.outbox_dir))),
            config_dir=Path(e.get("SILP_CONFIG_DIR", str(defaults.config_dir))),
            policy_file=Path(e.get("SILP_POLICY_FILE", str(defaults.policy_file))),
            vendor_registry=Path(e.get("SILP_VENDOR_REGISTRY", str(defaults.vendor_registry))),
            forge_dir=Path(e.get("SILP_FORGE_DIR", str(defaults.forge_dir))),
            web_dir=Path(e["SILP_WEB_DIR"]) if e.get("SILP_WEB_DIR") else None,
            model_profile=e.get("SILP_MODEL_PROFILE", defaults.model_profile),
            sim_mode=e.get("SILP_SIM_MODE", "false").lower() in ("1", "true", "yes"),
            sim_speed=float(e.get("SILP_SIM_SPEED", defaults.sim_speed)),
            public_register=e.get("SILP_DEMO_REGISTER", "false").lower() in ("1", "true", "yes"),
            search_provider=e.get("SILP_SEARCH_PROVIDER", defaults.search_provider),
            rate_limit_per_minute=int(e.get("SILP_RATE_LIMIT", defaults.rate_limit_per_minute)),
            allowed_hosts=tuple(
                h.strip() for h in e.get("SILP_ALLOWED_HOSTS", "").split(",") if h.strip()
            ),
            secrets={
                k: v
                for k, v in e.items()
                if k.endswith("_API_KEY") or k in ("SEARXNG_URL", "OLLAMA_BASE_URL")
            },
        )


class UnavailableLLM:
    """Stands in when no model is configured: planning fails with a message that says what to do."""

    def __init__(self, reason: str) -> None:
        self._reason = reason

    async def structured(
        self, role: str, messages: list[dict[str, str]], schema: type[Any], ctx: CallContext
    ) -> Structured[Any]:
        raise PermanentLLMError(self._reason)


@dataclass
class Runtime:
    """The assembled system."""

    settings: Settings
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    clock: Clock
    store: EventStore
    policy: PolicyEngine
    app: SilpApp
    forge: ForgeService
    admin: AdminService
    limiter: RateLimiter
    approvals: ApprovalService
    planning: PlanningService
    executor: Executor
    mail: FileMail
    http: httpx.AsyncClient
    model_ready: bool

    async def aclose(self) -> None:
        """Release connections."""
        await self.http.aclose()
        await self.engine.dispose()


def _search(settings: Settings, http: httpx.AsyncClient) -> SearchProvider | None:
    secrets = settings.secrets or {}
    match settings.search_provider:
        case "tavily" if secrets.get("TAVILY_API_KEY"):
            return TavilySearch(secrets["TAVILY_API_KEY"], http)
        case "brave" if secrets.get("BRAVE_API_KEY"):
            return BraveSearch(secrets["BRAVE_API_KEY"], http)
        case "searxng" if secrets.get("SEARXNG_URL"):
            return SearxngSearch(secrets["SEARXNG_URL"], http)
    return None  # "registry": vendors come from the registry file only


def _model(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    clock: Clock,
    http: httpx.AsyncClient,
) -> tuple[ModelRouter | UnavailableLLM, bool]:
    cfg = load_models_config(settings.config_dir / "models.yaml")
    secrets = settings.secrets or {}
    clients: dict[str, LLMClient] = {}
    for name, provider in cfg.providers.items():
        key = secrets.get(provider.api_key_env) if provider.api_key_env else None
        if provider.api_key_env and not key:
            continue  # a cloud provider without a key is simply not available
        # Use native Google SDK for google provider, OpenAI-compatible for others
        if name == "google" and key:
            clients[name] = GoogleGenAIClient(key)
        else:
            clients[name] = OpenAICompatClient(
                provider.base_url, key, http, reports_cost=provider.reports_cost
            )
    needed = {ref.provider for ref in cfg.profiles[settings.model_profile].values()}
    if not needed <= clients.keys():
        missing = ", ".join(
            f"{cfg.providers[p].api_key_env or p}" for p in sorted(needed - clients.keys())
        )
        return UnavailableLLM(f"no model is configured: set {missing}"), False
    router = ModelRouter(
        config=cfg,
        profile=settings.model_profile,
        clients=clients,
        recorder=DbUsageRecorder(sessions, clock),
        clock=clock,
    )
    return router, True


async def init_schema(rt: Runtime) -> None:
    """Create the tables directly. For dev, demos and tests; production runs the migrations."""
    await create_all(rt.engine)


def build_runtime(settings: Settings, *, clock: Clock | None = None) -> Runtime:
    """Assemble the system. Nothing here touches the network or the database yet."""
    engine = create_engine(settings.db_url)
    sessions = session_factory(engine)
    if clock is None:
        clock = (
            SimClock(datetime.now(UTC), settings.sim_speed) if settings.sim_mode else SystemClock()
        )
    http = httpx.AsyncClient(timeout=30.0)
    store = EventStore(sessions, clock)
    policy = PolicyEngine.from_file(
        settings.config_dir / "policies/default.yaml", override=settings.policy_file
    )
    model, model_ready = _model(settings, sessions, clock, http)

    vendors = YamlVendorRegistry(settings.vendor_registry)
    artifacts = LocalArtifactStore(settings.artifact_dir)
    skills = build_registry(
        artifacts=artifacts,
        vendors=vendors,
        history=StaticVendorHistory(),
        events=store,
        search=_search(settings, http),
        fetcher=HttpPageFetcher(http, clock),
        llm=model if model_ready else None,
        vendor_emails=vendors.emails(),
        config=load_skills_config(settings.config_dir / "skills.yaml"),
    )
    planning = PlanningService(Planner(model, skills, clock), store, sessions, clock)
    approvals = ApprovalService(store, sessions, policy, clock)
    auth = Authenticator(sessions, clock)
    mail = FileMail(settings.outbox_dir)
    executor = Executor(
        store=store,
        sessions=sessions,
        registry=skills,
        policy=policy,
        clock=clock,
        mail=mail,
        worker_id=f"worker-{os.getpid()}",
        config=ExecutorConfig(),
        on_task_failed=planning.replan_after_failure,
    )
    app = SilpApp(
        sessions=sessions,
        store=store,
        clock=clock,
        policy=policy,
        planning=planning,
        approvals=approvals,
        artifacts=artifacts,
        skills=skills,
        auth=auth,
        sim_mode=settings.sim_mode,
        public_register=settings.public_register,
    )
    return Runtime(
        settings=settings,
        engine=engine,
        sessions=sessions,
        clock=clock,
        store=store,
        policy=policy,
        app=app,
        forge=ForgeService(
            sessions,
            store,
            clock,
            skills,
            settings.forge_dir,
            LlmAuthor(model) if model_ready else None,
        ),
        admin=AdminService(sessions, clock, policy, auth),
        limiter=RateLimiter(clock, limit=settings.rate_limit_per_minute),
        approvals=approvals,
        planning=planning,
        executor=executor,
        mail=mail,
        http=http,
        model_ready=model_ready,
    )
