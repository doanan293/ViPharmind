import asyncio
import threading

import pytest

from pharma_agent.shared.concurrency import run_gated


async def test_a_cancelled_caller_keeps_its_permit_until_the_thread_finishes() -> None:
    gate = asyncio.Semaphore(1)
    first_running = threading.Event()
    release_first = threading.Event()
    started: list[str] = []

    def first() -> str:
        started.append("first")
        first_running.set()
        release_first.wait(timeout=10)
        return "first"

    def second() -> str:
        started.append("second")
        return "second"

    caller = asyncio.create_task(run_gated(gate, first))
    await asyncio.to_thread(first_running.wait, 10)
    caller.cancel()
    waiting = asyncio.create_task(run_gated(gate, second))
    await asyncio.sleep(0.1)
    assert started == ["first"]  # the permit is still held by the running thread
    release_first.set()
    assert await asyncio.wait_for(waiting, timeout=10) == "second"
    assert started == ["first", "second"]
    assert caller.cancelled()


async def test_a_failing_thread_releases_its_permit_and_raises() -> None:
    gate = asyncio.Semaphore(1)

    def boom() -> None:
        raise ValueError("no")

    with pytest.raises(ValueError, match="no"):
        await run_gated(gate, boom)
    assert await run_gated(gate, lambda: "ok") == "ok"
