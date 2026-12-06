"""`python -m silp_api`: serve the REST API (and the MCP endpoint at /mcp) with uvicorn."""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "silp_api.main:create",
        factory=True,
        host=os.environ.get("SILP_HOST", "127.0.0.1"),
        port=int(os.environ.get("SILP_PORT", "8000")),
    )
