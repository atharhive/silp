"""The built web app is served at /app/ without getting in the way of the API."""

from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_api.main import create_app
from silp_services.ratelimit import RateLimiter
from support_app import AppRig


async def client(sessions: async_sessionmaker[AsyncSession], tmp_path: Path) -> AsyncClient:
    web = tmp_path / "dist"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>Silp</title>")
    (web / "assets/app-abc.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("no")
    rig = AppRig(sessions, tmp_path, [])
    app = create_app(rig.app, rig.admin, RateLimiter(rig.rig.clock, limit=1000), web_dir=web)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://silp.test")


async def test_public_landing_page_at_root(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    web = tmp_path / "landing-dist"
    web.mkdir()
    (web / "index.html").write_text("<title>Silp app</title>")
    (web / "landing.html").write_text('<title>Silp landing</title><a href="/app/">Open</a>')
    rig = AppRig(sessions, tmp_path, [])
    app = create_app(rig.app, rig.admin, RateLimiter(rig.rig.clock, limit=1000), web_dir=web)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://silp.test") as c:
        res = await c.get("/")
    assert res.status_code == 200
    assert "Silp landing" in res.text and "/app/" in res.text


async def test_pages_assets_and_client_routes(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    async with await client(sessions, tmp_path) as c:
        assert "<title>Silp</title>" in (await c.get("/app/")).text
        reload = await c.get("/app/jobs/01ABC")  # a client-side route, reloaded
        assert reload.status_code == 200 and "<title>Silp</title>" in reload.text
        assert reload.headers["cache-control"] == "no-cache"
        asset = await c.get("/app/assets/app-abc.js")
        assert asset.text == "console.log(1)" and "immutable" in asset.headers["cache-control"]
        assert (await c.get("/app/assets/missing.js")).status_code == 404  # not a page
        assert (await c.get("/healthz")).status_code == 200  # the API is untouched


async def test_it_cannot_be_used_to_read_files_outside_the_app(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    async with await client(sessions, tmp_path) as c:
        for path in ("/app/../secret.txt", "/app/%2e%2e/secret.txt", "/app/..%2fsecret.txt"):
            r = await c.get(path)
            assert r.text != "no"  # whatever else it answers, it never hands the file over
