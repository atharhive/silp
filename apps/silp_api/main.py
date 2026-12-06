"""Process wiring for the API: one uvicorn app serving REST at /api/v1 and MCP at /mcp."""

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from silp_api.app import create_api
from silp_mcp import create_http_app
from silp_services.admin import AdminService
from silp_services.app import SilpApp
from silp_services.ratelimit import RateLimiter
from silp_services.runtime import Settings, build_runtime


def create_app(
    app: SilpApp,
    admin: AdminService,
    limiter: RateLimiter,
    *,
    on_close: Callable[[], Awaitable[None]] | None = None,
    allowed_hosts: Sequence[str] = (),
) -> FastAPI:
    """The API with the MCP endpoint mounted beside it."""
    mcp_app = create_http_app(app, limiter=limiter, allowed_hosts=allowed_hosts)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # The MCP session manager needs its own startup, which a mounted app does not get.
        try:
            async with mcp_app.router.lifespan_context(mcp_app):
                yield
        finally:
            if on_close is not None:
                await on_close()

    async def ready() -> bool:
        try:
            async with app.sessions() as session:
                await session.execute(text("SELECT 1"))
        except Exception:
            return False
        return True

    api = create_api(app, admin, limiter, ready=ready, lifespan=lifespan)
    api.mount("/", mcp_app)  # after the REST routes, so /api/v1 keeps winning; serves /mcp
    return api


def create() -> FastAPI:
    """uvicorn factory: `uvicorn silp_api.main:create --factory`."""
    rt = build_runtime(Settings.from_env())
    return create_app(
        rt.app, rt.admin, rt.limiter, on_close=rt.aclose, allowed_hosts=rt.settings.allowed_hosts
    )
