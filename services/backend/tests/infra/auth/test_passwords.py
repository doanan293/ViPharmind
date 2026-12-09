import asyncio
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi_users.password import PasswordHelper

from pharma_agent.infra.auth.passwords import FastapiUsersPasswordHasher


async def test_hash_and_verify_run_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    offloaded: list[str] = []
    real_to_thread = asyncio.to_thread

    async def recording_to_thread(
        func: Callable[..., Any], /, *args: Any, **kwargs: Any
    ) -> Any:
        offloaded.append(getattr(func, "__name__", ""))
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", recording_to_thread)
    hasher = FastapiUsersPasswordHasher(asyncio.Semaphore(2))
    hashed = await hasher.hash("correct horse")
    assert await hasher.verify("correct horse", hashed)
    assert not await hasher.verify("wrong", hashed)
    assert offloaded == ["hash", "verify_and_update", "verify_and_update"]


async def test_the_hasher_never_runs_more_hashes_than_its_gate_allows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock = threading.Lock()
    active = 0
    most = 0

    def slow_hash(_: PasswordHelper, password: str) -> str:
        nonlocal active, most
        with lock:
            active += 1
            most = max(most, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return password

    monkeypatch.setattr(PasswordHelper, "hash", slow_hash)
    hasher = FastapiUsersPasswordHasher(asyncio.Semaphore(1))
    await asyncio.gather(*(hasher.hash(f"p{i}") for i in range(4)))
    assert most == 1
