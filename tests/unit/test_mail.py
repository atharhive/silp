"""FileMail: the same idempotency key sends exactly once (FR-13, FR-14)."""

import asyncio
from pathlib import Path

from silp_adapters.mail import FileMail
from silp_core.executor import idempotency_key
from silp_core.skills import Mail

MAIL = Mail("vendor@example.test", "RFQ", "40 MT TMT")


async def test_second_send_with_same_key_is_a_noop(tmp_path: Path) -> None:
    box = FileMail(tmp_path)
    assert await box.send(MAIL, "k1") is True
    assert await box.send(MAIL, "k1") is False
    assert await box.send(MAIL, "k2") is True
    assert len(box.sent()) == 2
    leftovers = await asyncio.to_thread(lambda: list(tmp_path.glob(".tmp-*")))
    assert not leftovers  # no temp files left behind


async def test_concurrent_sends_of_one_key_deliver_once(tmp_path: Path) -> None:
    box = FileMail(tmp_path)
    results = await asyncio.gather(*[box.send(MAIL, "same") for _ in range(10)])
    assert results.count(True) == 1
    assert len(box.sent()) == 1


def test_idempotency_key_is_stable_and_scoped() -> None:
    assert idempotency_key("t1") == idempotency_key("t1")
    assert idempotency_key("t1") != idempotency_key("t2")
    assert idempotency_key("t1", "po") != idempotency_key("t1", "rfq")
