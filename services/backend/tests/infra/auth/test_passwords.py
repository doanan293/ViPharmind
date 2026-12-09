import asyncio
from collections.abc import Callable
from typing import Any

import pytest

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
    hasher = FastapiUsersPasswordHasher()
    hashed = await hasher.hash("correct horse")
    assert await hasher.verify("correct horse", hashed)
    assert not await hasher.verify("wrong", hashed)
    assert offloaded == ["hash", "verify_and_update", "verify_and_update"]
