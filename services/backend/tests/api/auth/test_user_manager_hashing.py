"""fastapi-users' Argon2 work runs in worker threads, not on the event loop."""

import asyncio
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any, override

import pytest
from fastapi.security import OAuth2PasswordRequestForm
from fastapi_users.db import BaseUserDatabase
from fastapi_users.exceptions import (
    InvalidPasswordException,
    InvalidResetPasswordToken,
)
from fastapi_users.jwt import generate_jwt
from fastapi_users.password import PasswordHelper

from pharma_agent.api.auth.users import (
    AppUser,
    OffloadedPasswordHelper,
    UserCreate,
    UserManager,
)
from pharma_agent.infra.persistence.postgres.tables import UserTable

SECRET = "s" * 40
PASSWORD = "S3cure-password!"


class MemoryUsers(BaseUserDatabase[AppUser, uuid.UUID]):
    def __init__(self) -> None:
        self.users: dict[uuid.UUID, AppUser] = {}

    @override
    async def get(self, id: uuid.UUID) -> AppUser | None:
        return self.users.get(id)

    @override
    async def get_by_email(self, email: str) -> AppUser | None:
        return next((u for u in self.users.values() if u.email == email), None)

    @override
    async def create(self, create_dict: dict[str, Any]) -> AppUser:
        user = UserTable(id=uuid.uuid4(), is_active=True, **create_dict)
        self.users[user.id] = user
        return user

    @override
    async def update(self, user: AppUser, update_dict: dict[str, Any]) -> AppUser:
        for key, value in update_dict.items():
            setattr(user, key, value)
        return user

    @override
    async def delete(self, user: AppUser) -> None:
        self.users.pop(user.id, None)


class ThreadSpy:
    """Records the function names `asyncio.to_thread` was asked to run."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.names: list[str] = []
        real = asyncio.to_thread

        async def recording(func: Callable[..., Any], /, *args: Any) -> Any:
            self.names.append(getattr(func, "__name__", ""))
            return await real(func, *args)

        monkeypatch.setattr(asyncio, "to_thread", recording)


def manager() -> tuple[UserManager, MemoryUsers]:
    users = MemoryUsers()
    return UserManager(users, SECRET, gate=asyncio.Semaphore(2)), users


async def registered(users_manager: UserManager) -> AppUser:
    return await users_manager.create(
        UserCreate(email="an@example.com", password=PASSWORD)
    )


def form(email: str, password: str) -> OAuth2PasswordRequestForm:
    return OAuth2PasswordRequestForm(username=email, password=password)


async def test_register_hashes_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users_manager, _ = manager()
    spy = ThreadSpy(monkeypatch)
    user = await registered(users_manager)
    assert spy.names == ["hash"]
    assert user.hashed_password != PASSWORD


async def test_register_rejects_a_weak_password_without_hashing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users_manager, _ = manager()
    spy = ThreadSpy(monkeypatch)
    with pytest.raises(InvalidPasswordException):
        await users_manager.create(UserCreate(email="an@example.com", password="1"))
    assert spy.names == []


async def test_login_verifies_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users_manager, _ = manager()
    await registered(users_manager)
    spy = ThreadSpy(monkeypatch)
    assert await users_manager._check_password(form("an@example.com", PASSWORD))
    assert spy.names == ["verify_and_update"]
    assert await users_manager._check_password(form("an@example.com", "bad")) is None


async def test_login_of_an_unknown_user_still_hashes_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users_manager, _ = manager()
    spy = ThreadSpy(monkeypatch)
    assert await users_manager._check_password(form("no@example.com", PASSWORD)) is None
    assert spy.names == ["hash"]


async def test_reset_password_checks_and_hashes_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users_manager, users = manager()
    user = await registered(users_manager)
    spy = ThreadSpy(monkeypatch)
    captured: list[str] = []

    async def capture(_: AppUser, token: str, __: object = None) -> None:
        captured.append(token)

    monkeypatch.setattr(users_manager, "on_after_forgot_password", capture)
    await users_manager.forgot_password(user)
    assert spy.names == ["hash"]
    spy.names.clear()
    await users_manager.reset_password(captured[0], "N3w-password!!")
    assert spy.names == ["verify_and_update", "hash"]
    assert await users_manager._check_password(form("an@example.com", "N3w-password!!"))
    assert len(users.users) == 1


async def test_reset_password_with_a_bad_token_is_still_rejected() -> None:
    users_manager, _ = manager()
    await registered(users_manager)
    with pytest.raises(InvalidResetPasswordToken):
        await users_manager.reset_password("garbage", "N3w-password!!")
    forged = generate_jwt(
        {"sub": "nope", "aud": users_manager.reset_password_token_audience}, SECRET, 60
    )
    with pytest.raises(InvalidResetPasswordToken):
        await users_manager.reset_password(forged, "N3w-password!!")


async def test_oauth_signup_hashes_its_random_password_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users_manager, users = manager()

    async def add_account(user: AppUser, _: dict[str, Any]) -> AppUser:
        return user

    monkeypatch.setattr(users, "add_oauth_account", add_account, raising=False)
    monkeypatch.setattr(users, "get_by_oauth_account", _missing, raising=False)
    spy = ThreadSpy(monkeypatch)
    await users_manager.oauth_callback(
        "google", "tok", "gid", "g@example.com", is_verified_by_default=True
    )
    assert spy.names == ["hash"]


async def _missing(*_: object) -> None:
    return None


class OverlapProbe:
    """Stands in for Argon2 and records how many calls ran at the same time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = 0
        self.most_at_once = 0

    def work(self) -> None:
        with self._lock:
            self._active += 1
            self.most_at_once = max(self.most_at_once, self._active)
        time.sleep(0.05)
        with self._lock:
            self._active -= 1


async def test_prepared_hashes_never_exceed_the_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = OverlapProbe()

    def slow_hash(_: PasswordHelper, password: str) -> str:
        probe.work()
        return f"h:{password}"

    monkeypatch.setattr(PasswordHelper, "hash", slow_hash)
    helper = OffloadedPasswordHelper(asyncio.Semaphore(1))
    await asyncio.gather(*(helper.prepare_hash(f"p{i}") for i in range(4)))
    assert probe.most_at_once == 1
    assert helper.hash("p0") == "h:p0"


async def test_a_wider_gate_lets_hashes_overlap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = OverlapProbe()

    def slow_hash(_: PasswordHelper, password: str) -> str:
        probe.work()
        return f"h:{password}"

    monkeypatch.setattr(PasswordHelper, "hash", slow_hash)
    helper = OffloadedPasswordHelper(asyncio.Semaphore(4))
    await asyncio.gather(*(helper.prepare_hash(f"p{i}") for i in range(4)))
    assert probe.most_at_once > 1
