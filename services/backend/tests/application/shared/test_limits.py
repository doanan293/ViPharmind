import pytest

from pharma_agent.application.errors import RateLimited
from pharma_agent.application.shared.limits import HOUR, Limit, LimitSlots
from tests.account_fakes import InMemoryLimiter, MutableClock


async def test_take_all_gives_back_what_it_took_when_a_later_limit_is_spent() -> None:
    clock = MutableClock()
    limiter = InMemoryLimiter(clock)
    slots = LimitSlots(limiter)
    assert await limiter.acquire("b", limit=1, window_seconds=HOUR) is None
    with pytest.raises(RateLimited):
        await slots.take_all([Limit("a", 1, HOUR), Limit("b", 1, HOUR)])
    # "a" was given back, so it can be taken again.
    taken = await slots.take_all([Limit("a", 1, HOUR)])
    assert [item.key for item in taken] == ["a"]


async def test_release_all_frees_every_slot() -> None:
    limiter = InMemoryLimiter(MutableClock())
    slots = LimitSlots(limiter)
    limits = [Limit("a", 1, HOUR), Limit("b", 1, HOUR)]
    taken = await slots.take_all(limits)
    await slots.release_all(taken)
    assert len(await slots.take_all(limits)) == 2
