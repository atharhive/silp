"""`python -m amber_client --url http://localhost:8000/mcp --key silp_... --project ID "text"`.

Run it with a `service` key. While it waits, approve the requests in the Silp web app, on
Telegram, or with `POST /api/v1/approvals/{id}/decide`.
"""

import argparse
import asyncio

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from amber_client.client import AmberReport, print_report, run_job


async def say_waiting(report: AmberReport) -> None:
    print(f"  waiting for a human to decide {report.approval_ids} ...")
    await asyncio.sleep(2)


async def main() -> None:
    parser = argparse.ArgumentParser(prog="amber_client")
    parser.add_argument("--url", default="http://127.0.0.1:8000/mcp")
    parser.add_argument("--key", required=True, help="a Silp API key with the service role")
    parser.add_argument("--project", required=True)
    parser.add_argument("text", help="the request, in plain English")
    args = parser.parse_args()
    http = httpx2.AsyncClient(headers={"X-API-Key": args.key})
    async with Client(streamable_http_client(args.url, http_client=http)) as client:
        report = await run_job(client, args.project, args.text, waiting_on_humans=say_waiting)
    print("\n".join(report.log))
    print_report(report)


if __name__ == "__main__":
    asyncio.run(main())
