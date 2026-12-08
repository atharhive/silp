"""Run invented code somewhere it cannot hurt anything (PRD section 15, step 4).

With Docker: no network, read-only root, 512 MB, 1 CPU, 64 processes, non-root, no capabilities,
60 seconds. Without Docker: a child process with CPU, memory and file-size limits and an empty
environment, reported as `reduced` so people can see it is a weaker guarantee (docs/adr/0006).
"""

import asyncio
import contextlib
import json
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# resource module is Unix-only
try:
    import resource

    HAS_RESOURCE = True
except ImportError:
    HAS_RESOURCE = False

RUNNER = Path(__file__).with_name("runner.py")
IMAGE = "python:3.12-alpine"
TIMEOUT_S = 60


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    level: str  # "container" or "reduced"
    output: dict[str, Any] | None
    detail: str  # the tail of stderr, or why it failed
    duration_ms: int
    timed_out: bool = False


def _limits() -> None:  # runs in the child before exec
    if not HAS_RESOURCE:
        return  # Windows: no resource limits available, rely on Docker if available
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 2**20, 512 * 2**20))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1 * 2**20, 1 * 2**20))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))


class Sandbox:
    def __init__(self, *, prefer_container: bool = True, timeout_s: float = TIMEOUT_S) -> None:
        self._prefer = prefer_container
        self._timeout = timeout_s
        self._container: bool | None = None

    async def level(self) -> str:
        """`container` when Docker and the image are usable, otherwise `reduced`."""
        if self._container is None:
            self._container = self._prefer and await self._docker_ready()
        return "container" if self._container else "reduced"

    @staticmethod
    async def _docker_ready() -> bool:
        if shutil.which("docker") is None:
            return False
        try:
            proc = await asyncio.create_subprocess_exec(
                "docker",
                "image",
                "inspect",
                IMAGE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            return await asyncio.wait_for(proc.wait(), 15) == 0
        except (OSError, TimeoutError):
            return False

    async def run(self, mode: str, package: Path, stdin: bytes = b"") -> SandboxResult:
        """`mode` is `test` or `call`. Never raises for a failing skill: the result says so."""
        level = await self.level()
        started = time.monotonic()
        if level == "container":
            name = f"silp-forge-{time.monotonic_ns()}"
            argv = [
                "docker",
                "run",
                "--rm",
                "-i",
                "--name",
                name,
                "--network",
                "none",
                "--read-only",
                "--tmpfs",
                "/tmp:size=16m",  # noqa: S108 - inside the container
                "--memory",
                "512m",
                "--cpus",
                "1",
                "--pids-limit",
                "64",
                "--user",
                "65534:65534",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "-v",
                f"{package.resolve()}:/pkg:ro",
                "-v",
                f"{RUNNER}:/runner.py:ro",
                IMAGE,
                "python",
                "-B",
                "/runner.py",
                mode,
                "/pkg",
            ]
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        else:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-B",
                str(RUNNER),
                mode,
                str(package.resolve()),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={},
                preexec_fn=_limits,
                cwd=str(package.resolve()),
            )
        try:
            out, err = await asyncio.wait_for(proc.communicate(stdin), self._timeout)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            if level == "container":
                kill = await asyncio.create_subprocess_exec(
                    "docker",
                    "kill",
                    name,
                    stderr=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                )
                await kill.wait()
            return SandboxResult(
                False,
                level,
                None,
                f"timed out after {self._timeout:g} s",
                int((time.monotonic() - started) * 1000),
                True,
            )
        ms = int((time.monotonic() - started) * 1000)
        parsed: dict[str, Any] | None = None
        with contextlib.suppress(ValueError):
            parsed = (
                json.loads(out.decode(errors="replace").strip().splitlines()[-1])
                if out.strip()
                else None
            )
        tail = err.decode(errors="replace")[-600:]
        return SandboxResult(proc.returncode == 0 and parsed is not None, level, parsed, tail, ms)
