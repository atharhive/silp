"""Process wiring for the API: one uvicorn app serving REST at /api/v1 and MCP at /mcp."""

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import text

from silp_api.app import create_api
from silp_mcp import create_http_app
from silp_services.admin import AdminService
from silp_services.app import SilpApp
from silp_services.forge import ForgeService
from silp_services.ratelimit import RateLimiter
from silp_services.runtime import Settings, build_runtime


def create_app(
    app: SilpApp,
    admin: AdminService,
    limiter: RateLimiter,
    *,
    on_close: Callable[[], Awaitable[None]] | None = None,
    allowed_hosts: Sequence[str] = (),
    web_dir: Path | None = None,
    forge: ForgeService | None = None,
) -> FastAPI:
    """The API with the MCP endpoint mounted beside it."""
    mcp_app = create_http_app(app, limiter=limiter, allowed_hosts=allowed_hosts)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # The MCP session manager needs its own startup, which a mounted app does not get.
        if forge is not None:
            await forge.load_active()  # approved invented skills are available from the start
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

    api = create_api(app, admin, limiter, ready=ready, lifespan=lifespan, forge=forge)
    if web_dir is not None and (web_dir / "index.html").is_file():
        _serve_web(api, web_dir.resolve())
    api.mount("/", mcp_app)  # after the REST routes, so /api/v1 keeps winning; serves /mcp
    return api


def _serve_web(api: FastAPI, root: Path) -> None:
    """The built web app at /app/. Unknown paths get index.html so client-side routes reload."""
    index = root / "index.html"
    landing = root / "landing.html"

    if landing.is_file():

        @api.get("/", include_in_schema=False)
        async def landing_page() -> FileResponse:
            return FileResponse(landing, headers={"Cache-Control": "no-cache"})

    @api.get("/app", include_in_schema=False)
    @api.get("/app/{path:path}", include_in_schema=False)
    async def web(path: str = "") -> FileResponse:
        target = (root / path).resolve()
        if target.is_file() and target.is_relative_to(root):
            immutable = target.parent.name == "assets"  # hashed file names never change
            headers = {"Cache-Control": "public, max-age=31536000, immutable"} if immutable else {}
            return FileResponse(target, headers=headers)
        if path.startswith("assets/") or "." in Path(path).name:
            raise HTTPException(404, "not found")  # a missing file is not a page
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def create() -> FastAPI:
    """uvicorn factory: `uvicorn silp_api.main:create --factory`."""
    rt = build_runtime(Settings.from_env())
    return create_app(
        rt.app,
        rt.admin,
        rt.limiter,
        on_close=rt.aclose,
        allowed_hosts=rt.settings.allowed_hosts,
        web_dir=rt.settings.web_dir,
        forge=rt.forge,
    )
