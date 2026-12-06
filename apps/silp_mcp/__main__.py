"""`python -m silp_mcp`: MCP over stdio (default) or streamable HTTP.

stdio identifies the caller by SILP_API_KEY, given once through the environment. For HTTP the
caller sends its own key with every request.
"""

import asyncio
import os
import sys

import uvicorn

from silp_mcp import build_mcp, create_http_app
from silp_services.runtime import Settings, build_runtime, init_schema


async def serve_stdio() -> None:
    key = os.environ.get("SILP_API_KEY", "").strip()
    if not key:
        sys.exit(
            "cannot start: SILP_API_KEY is not set (create one with `silp_services create-admin`)"
        )
    rt = build_runtime(Settings.from_env())
    try:
        await build_mcp(rt.app, stdio_key=key, limiter=rt.limiter).run_stdio_async()
    finally:
        await rt.aclose()


async def serve_http() -> None:
    rt = build_runtime(Settings.from_env())
    if os.environ.get("SILP_INIT_SCHEMA") == "1":  # dev convenience; production migrates
        await init_schema(rt)
    config = uvicorn.Config(
        create_http_app(rt.app, limiter=rt.limiter, allowed_hosts=rt.settings.allowed_hosts),
        host=os.environ.get("SILP_HOST", "127.0.0.1"),
        port=int(os.environ.get("SILP_MCP_PORT", "8082")),
    )
    try:
        await uvicorn.Server(config).serve()
    finally:
        await rt.aclose()


if __name__ == "__main__":
    asyncio.run(serve_http() if "--http" in sys.argv else serve_stdio())
