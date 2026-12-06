"""Offline mode helpers: detect a running Ollama (never install it) and block other hosts."""

import socket
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx

from silp_core.errors import OfflineViolation


@dataclass(frozen=True)
class OllamaStatus:
    """Whether Ollama answers, and which models it already has."""

    running: bool
    models: tuple[str, ...]


async def detect_ollama(
    base_url: str, http: httpx.AsyncClient, timeout_seconds: float = 2.0
) -> OllamaStatus:
    """Ask a local Ollama which models it has. A closed port is a normal 'not running' answer."""
    root = base_url.rstrip("/").removesuffix("/v1")
    try:
        resp = await http.get(f"{root}/api/tags", timeout=timeout_seconds)
        resp.raise_for_status()
        names = tuple(m["name"] for m in resp.json().get("models", []))
    except (httpx.HTTPError, ValueError, KeyError):
        return OllamaStatus(running=False, models=())
    return OllamaStatus(running=True, models=names)


def missing_models(status: OllamaStatus, wanted: Iterable[str]) -> list[str]:
    """Models the offline profile needs that Ollama does not have yet."""
    have = {m.removesuffix(":latest") for m in status.models}
    return sorted({w for w in wanted if w.removesuffix(":latest") not in have})


def pull_hints(missing: Iterable[str]) -> list[str]:
    """Commands for the user to run themselves. Silp never pulls models."""
    return [f"ollama pull {m}" for m in missing]


@contextmanager
def socket_guard(allowed_hosts: Iterable[str]) -> Iterator[None]:
    """Refuse any TCP connection to a host outside `allowed_hosts` while active (T-OFF-01).

    Hostnames are resolved once up front so the check works on the IP asyncio connects to.
    Unix sockets are untouched.
    """
    allowed: set[str] = set()
    for host in allowed_hosts:
        allowed.add(host)
        allowed.update(str(info[4][0]) for info in socket.getaddrinfo(host, None))

    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def _check(sock: socket.socket, address: Any) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in allowed:
            raise OfflineViolation(f"offline mode blocked a connection to {address[0]}")

    def guarded_connect(self: socket.socket, address: Any) -> None:
        _check(self, address)
        original_connect(self, address)

    def guarded_connect_ex(self: socket.socket, address: Any) -> int:
        _check(self, address)
        return original_connect_ex(self, address)

    socket.socket.connect = guarded_connect  # type: ignore[method-assign,assignment]
    socket.socket.connect_ex = guarded_connect_ex  # type: ignore[method-assign,assignment]
    try:
        yield
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.socket.connect_ex = original_connect_ex  # type: ignore[method-assign]
