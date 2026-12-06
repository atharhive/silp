"""Process wiring for the API: one uvicorn app serving REST at /api/v1 and MCP at /mcp."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from silp_api.app import create_api
from silp_mcp import create_http_app
from silp_services.runtime import Runtime, Settings, build_runtime


def create_app(rt: Runtime) -> FastAPI:
    """The API for an assembled runtime, with the MCP endpoint mounted beside it."""
    mcp_app = create_http_app(rt.app, limiter=rt.limiter)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # The MCP session manager needs its own startup, which a mounted app does not get.
        try:
            async with mcp_app.router.lifespan_context(mcp_app):
                yield
        finally:
            await rt.aclose()

    async def ready() -> bool:
        try:
            async with rt.sessions() as session:
                await session.execute(text("SELECT 1"))
        except Exception:
            return False
        return True

    api = create_api(rt.app, rt.admin, rt.limiter, ready=ready, lifespan=lifespan)
    api.mount("/", mcp_app)  # after the REST routes, so /api/v1 keeps winning; serves /mcp
    return api


def create() -> FastAPI:
    """uvicorn factory: `uvicorn silp_api.main:create --factory`."""
    return create_app(build_runtime(Settings.from_env()))
