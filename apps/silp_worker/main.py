"""Worker process: executes tasks and does the periodic housekeeping."""

import asyncio
import contextlib
import logging
import signal
from collections.abc import Awaitable, Callable
from types import FrameType

from silp_core.executor import ApprovalService
from silp_services.runtime import Runtime, Settings, build_runtime

log = logging.getLogger("silp.worker")
HOUSEKEEPING_SECONDS = 30.0


async def housekeeping(
    approvals: ApprovalService,
    escalation_hours: Callable[[], int],
    stop: asyncio.Event,
    every: float,
    sync: Callable[[], Awaitable[object]] | None = None,
) -> None:
    """Escalate approvals nobody answered. A failure is logged and tried again next round."""
    while not stop.is_set():
        try:
            moved = await approvals.escalate_overdue(
                escalation_hours()
            )  # read each round: edits apply
            if moved:
                log.info("escalated %d overdue approval(s) to an admin", moved)
        except Exception:
            log.exception("approval escalation failed")
        if sync is not None:
            try:
                await sync()  # pick up skills an admin approved in the API process
            except Exception:
                log.exception("could not load approved skills")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=every)


async def run_worker(rt: Runtime, stop: asyncio.Event) -> None:
    """Run until `stop` is set; in-flight work gets a short drain, the rest is resumed later."""
    side = asyncio.create_task(
        housekeeping(
            rt.approvals,
            lambda: rt.policy.config.escalation_hours,
            stop,
            HOUSEKEEPING_SECONDS,
            sync=rt.forge.load_active,
        )
    )
    await rt.forge.load_active()
    try:
        await rt.executor.run(stop)
    finally:
        stop.set()
        await side


async def main() -> None:
    """Entry point: `python -m silp_worker`."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    rt = build_runtime(Settings.from_env())
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    # Signal handling: Unix uses add_signal_handler, Windows uses signal.signal
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
    except NotImplementedError:
        # Windows: signal handlers must be synchronous
        def handle_signal(signum: int, frame: FrameType | None) -> None:
            stop.set()

        signal.signal(signal.SIGINT, handle_signal)
        signal.signal(signal.SIGTERM, handle_signal)

    log.info("worker started (model ready: %s)", rt.model_ready)
    try:
        await run_worker(rt, stop)
    finally:
        await rt.aclose()
        log.info("worker stopped")
