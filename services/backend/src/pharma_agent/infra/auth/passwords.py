"""PasswordHasher backed by fastapi-users' PasswordHelper (the hashes login checks)."""

import asyncio

from fastapi_users.password import PasswordHelper

from pharma_agent.shared.concurrency import run_gated


class FastapiUsersPasswordHasher:
    """Hashes and verifies passwords the same way fastapi-users does at login.

    Argon2 takes tens of milliseconds and tens of megabytes, so both calls run in a
    worker thread, at most as many at once as the shared `gate` allows.
    """

    def __init__(self, gate: asyncio.Semaphore) -> None:
        """Use fastapi-users' default PasswordHelper; `gate` bounds concurrent work."""
        self._helper = PasswordHelper()
        self._gate = gate

    async def hash(self, password: str) -> str:
        """Hash `password` for storage."""
        return await run_gated(self._gate, self._helper.hash, password)

    async def verify(self, password: str, hashed: str) -> bool:
        """Whether `password` matches `hashed`."""
        verified, _ = await run_gated(
            self._gate, self._helper.verify_and_update, password, hashed
        )
        return verified
