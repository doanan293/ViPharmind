"""PasswordHasher backed by fastapi-users' PasswordHelper (the hashes login checks)."""

import asyncio

from fastapi_users.password import PasswordHelper


class FastapiUsersPasswordHasher:
    """Hashes and verifies passwords the same way fastapi-users does at login.

    Argon2 takes tens of milliseconds, so both calls run in a worker thread.
    """

    def __init__(self) -> None:
        """Use fastapi-users' default PasswordHelper."""
        self._helper = PasswordHelper()

    async def hash(self, password: str) -> str:
        """Hash `password` for storage."""
        return await asyncio.to_thread(self._helper.hash, password)

    async def verify(self, password: str, hashed: str) -> bool:
        """Whether `password` matches `hashed`."""
        verified, _ = await asyncio.to_thread(
            self._helper.verify_and_update, password, hashed
        )
        return verified
