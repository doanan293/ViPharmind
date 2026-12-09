"""Bounded work in worker threads."""

import asyncio
from collections.abc import Callable


async def run_gated[**P, T](
    gate: asyncio.Semaphore, func: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    """Run blocking `func` in a worker thread while holding one permit of `gate`.

    The permit is held until the thread has finished, even when the caller is
    cancelled: a cancelled caller cannot stop the thread, so releasing earlier would let
    more threads run than `gate` allows.
    """
    await gate.acquire()
    try:
        task = asyncio.ensure_future(asyncio.to_thread(func, *args, **kwargs))
    except BaseException:
        gate.release()
        raise
    task.add_done_callback(lambda done: _release(gate, done))
    return await asyncio.shield(task)


def _release[T](gate: asyncio.Semaphore, done: asyncio.Future[T]) -> None:
    gate.release()
    if not done.cancelled():
        # Mark a failure nobody awaits (the caller was cancelled) as seen.
        done.exception()
