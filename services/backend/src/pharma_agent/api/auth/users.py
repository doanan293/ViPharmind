"""fastapi-users wiring: cookie sessions, registration, current user and Google OAuth.

Sessions are backed by the access_tokens table.

Every session is a database row, so logging out or revoking a session takes effect at
once. PHARMA_AUTH__JWT_SECRET only signs the short-lived OAuth state and the user
manager's reset and verification tokens; there is no JWT login.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Protocol, override

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from fastapi_users import (
    BaseUserManager,
    FastAPIUsers,
    UUIDIDMixin,
    exceptions,
    schemas,
)
from fastapi_users.authentication import AuthenticationBackend, CookieTransport
from fastapi_users.authentication.strategy.db import (
    AccessTokenDatabase,
    AccessTokenProtocol,
    DatabaseStrategy,
)
from fastapi_users.db import BaseUserDatabase
from fastapi_users.jwt import decode_jwt
from fastapi_users.models import OAuthAccountProtocol
from fastapi_users.password import PasswordHelper
from httpx_oauth.clients.google import GoogleOAuth2
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharma_agent.api.auth.client_ip import request_client_ip
from pharma_agent.application.account.errors import DeliveryFailed, RateLimited
from pharma_agent.application.account.messages import locale_from_accept_language
from pharma_agent.application.account.passwords import password_problem
from pharma_agent.application.account.service import AccountService
from pharma_agent.shared.concurrency import run_gated
from pharma_agent.shared.settings import AuthSettings

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "pharma_session"
# `last_used_at` is written at most this often, not on every authenticated request.
SESSION_TOUCH_INTERVAL = timedelta(minutes=5)


class AppUser(Protocol):
    """What the auth glue reads of a user row; the wiring supplies the table.

    Declared in full (instead of extending fastapi-users' `UserOAuthProtocol`, which is
    a protocol only in our stub) so it also works at runtime.
    """

    id: uuid.UUID
    email: str
    hashed_password: str
    is_active: bool
    is_superuser: bool
    is_verified: bool
    email_verified_at: datetime | None

    @property
    def oauth_accounts(self) -> Sequence[OAuthAccountProtocol[uuid.UUID]]:
        """Linked Google accounts."""
        ...


class AppAccessToken(AccessTokenProtocol[uuid.UUID], Protocol):
    """What the auth glue reads of a session row; the wiring supplies the table."""

    last_used_at: datetime | None


SessionFactoryResolver = Callable[[Request], async_sessionmaker[AsyncSession]]
UserDatabase = BaseUserDatabase[AppUser, uuid.UUID]
SessionDatabase = AccessTokenDatabase[AppAccessToken]
UserDatabaseFactory = Callable[[AsyncSession], UserDatabase]
SessionDatabaseFactory = Callable[[AsyncSession], SessionDatabase]
SessionLogin = Callable[[uuid.UUID], Awaitable[Response]]


class UserRead(schemas.BaseUser[uuid.UUID]):
    """Registration and Google association responses; /users/me returns AccountView."""

    display_name: str = ""


class UserCreate(schemas.BaseUserCreate):
    """Registration request body: the fastapi-users fields plus a display name."""

    display_name: str = ""


def _password_gate(container: object) -> asyncio.Semaphore:
    """The container's gate on concurrent password hashing.

    Raises:
        RuntimeError: If the app has no container yet, so nothing bounds the hashing.
    """
    gate = getattr(container, "password_gate", None)
    if not isinstance(gate, asyncio.Semaphore):
        raise RuntimeError("the container has no password gate: the app is not started")
    return gate


def _client_ip(request: Request | None) -> str | None:
    return None if request is None else request_client_ip(request)


def _already_exists() -> HTTPException:
    return HTTPException(status_code=400, detail="OAUTH_USER_ALREADY_EXISTS")


class OffloadedPasswordHelper(PasswordHelper):
    """PasswordHelper whose Argon2 work can be done in a worker thread ahead of the call.

    fastapi-users calls `hash` and `verify_and_update` synchronously from its async
    methods. The manager awaits `prepare_*` first, which runs the work off the event
    loop and keeps the result; the library's call then takes that result. A call that
    was not prepared still computes inline, so behaviour never changes.
    """

    def __init__(self, gate: asyncio.Semaphore) -> None:
        """Start with nothing prepared; `gate` bounds concurrent Argon2 work."""
        super().__init__()
        self._gate = gate
        self._hashes: dict[str, str] = {}
        self._verdicts: dict[tuple[str, str], tuple[bool, str | None]] = {}
        self._generated: list[str] = []

    async def prepare_hash(self, password: str) -> None:
        """Hash `password` in a thread; the next `hash(password)` returns that hash."""
        self._hashes[password] = await run_gated(self._gate, super().hash, password)

    async def prepare_verify(self, password: str, hashed: str) -> None:
        """Check `password` in a thread; the next identical `verify_and_update` takes it."""
        self._verdicts[(password, hashed)] = await run_gated(
            self._gate, super().verify_and_update, password, hashed
        )

    async def prepare_generated(self) -> None:
        """Generate a random password and hash it in a thread, for the next `generate`."""
        password = super().generate()
        await self.prepare_hash(password)
        self._generated.append(password)

    @override
    def hash(self, password: str) -> str:
        """The prepared hash of `password`, or a fresh one."""
        prepared = self._hashes.pop(password, None)
        return prepared if prepared is not None else super().hash(password)

    @override
    def verify_and_update(
        self, plain_password: str, hashed_password: str
    ) -> tuple[bool, str | None]:
        """The prepared verdict for this pair, or a fresh one."""
        prepared = self._verdicts.pop((plain_password, hashed_password), None)
        if prepared is not None:
            return prepared
        return super().verify_and_update(plain_password, hashed_password)

    @override
    def generate(self) -> str:
        """The prepared random password, or a fresh one."""
        return self._generated.pop() if self._generated else super().generate()


class UserManager(UUIDIDMixin, BaseUserManager[AppUser, uuid.UUID]):
    """User manager with the app's password, login-limit and OAuth linking rules.

    Without an AccountService, login is not rate limited and no verification code is
    sent after registration.
    """

    def __init__(
        self,
        user_db: UserDatabase,
        secret: str,
        *,
        gate: asyncio.Semaphore,
        account: AccountService | None = None,
        request: Request | None = None,
    ) -> None:
        """Use `secret` for reset and verification tokens.

        `gate` bounds the Argon2 work, shared with every other hashing path;
        `account` adds login limits and verification emails; `request` supplies the
        client IP and locale.
        """
        self._helper = OffloadedPasswordHelper(gate)
        super().__init__(user_db, self._helper)
        self.reset_password_token_secret = secret
        self.verification_token_secret = secret
        self._account = account
        self._request = request

    @override
    async def validate_password(
        self, password: str, user: schemas.UC | AppUser
    ) -> None:
        """Reject a password that breaks the domain password rules.

        Raises:
            InvalidPasswordException: With the rule's reason.
        """
        problem = password_problem(password)
        if problem is not None:
            raise exceptions.InvalidPasswordException(reason=problem)

    @override
    async def authenticate(
        self, credentials: OAuth2PasswordRequestForm
    ) -> AppUser | None:
        """Check email and password, counting failures per account and client IP.

        Returns None on wrong credentials.

        Raises:
            HTTPException: 403 EMAIL_NOT_VERIFIED when the email is not verified yet.
            RateLimited: When the AccountService refuses further attempts.
        """
        ip = _client_ip(self._request)
        if self._account is not None:
            await self._account.check_login_allowed(credentials.username, ip)
        user = await self._check_password(credentials)
        if user is None:
            if self._account is not None:
                await self._account.record_login_failure(credentials.username, ip)
            return None
        if user.email_verified_at is None:
            raise HTTPException(status_code=403, detail="EMAIL_NOT_VERIFIED")
        return user

    async def _check_password(
        self, credentials: OAuth2PasswordRequestForm
    ) -> AppUser | None:
        """fastapi-users' `authenticate`, with its Argon2 work off the event loop.

        An unknown email still hashes a dummy password, so timing does not tell whether
        the account exists.
        """
        try:
            user = await self.get_by_email(credentials.username)
        except exceptions.UserNotExists:
            await self._helper.prepare_hash(credentials.password)
            self._helper.hash(credentials.password)
            return None
        await self._helper.prepare_verify(credentials.password, user.hashed_password)
        verified, upgraded_hash = self._helper.verify_and_update(
            credentials.password, user.hashed_password
        )
        if not verified:
            return None
        if upgraded_hash is not None:
            await self.user_db.update(user, {"hashed_password": upgraded_hash})
        return user

    @override
    async def create(
        self,
        user_create: schemas.UC,
        safe: bool = False,
        request: Request | None = None,
    ) -> AppUser:
        """Register a user, hashing the password off the event loop."""
        await self.validate_password(user_create.password, user_create)
        await self._helper.prepare_hash(user_create.password)
        return await super().create(user_create, safe, request)

    @override
    async def forgot_password(
        self, user: AppUser, request: Request | None = None
    ) -> None:
        """Start a reset, hashing the password fingerprint off the event loop."""
        await self._helper.prepare_hash(user.hashed_password)
        await super().forgot_password(user, request)

    @override
    async def reset_password(
        self, token: str, password: str, request: Request | None = None
    ) -> AppUser:
        """Reset a password, checking the token's fingerprint off the event loop."""
        try:
            data = decode_jwt(
                token,
                self.reset_password_token_secret,
                [self.reset_password_token_audience],
            )
            user = await self.get(self.parse_id(data["sub"]))
            await self._helper.prepare_verify(
                user.hashed_password, data["password_fgpt"]
            )
        except (jwt.PyJWTError, KeyError, exceptions.FastAPIUsersException):
            # super() rejects the token with the right error.
            pass
        return await super().reset_password(token, password, request)

    @override
    async def _update(self, user: AppUser, update_dict: dict[str, Any]) -> AppUser:
        """Apply an update, hashing a new password off the event loop."""
        new_password = update_dict.get("password")
        if new_password is not None:
            await self.validate_password(new_password, user)
            await self._helper.prepare_hash(new_password)
        return await super()._update(user, update_dict)

    @override
    async def on_after_register(
        self, user: AppUser, request: Request | None = None
    ) -> None:
        """Send an email verification code to the new account.

        A rate limit or delivery failure is only logged; the user can ask again later.
        """
        if self._account is None or not user.email:
            return
        locale = locale_from_accept_language(
            None if request is None else request.headers.get("accept-language")
        )
        try:
            await self._account.request_email_verification(
                user.email, locale=locale, client_ip=_client_ip(request)
            )
        except (RateLimited, DeliveryFailed) as exc:
            # The user can ask for the code again from the verification step.
            logger.warning("no verification code after registration: %s", exc)

    @override
    async def oauth_callback(
        self,
        oauth_name: str,
        access_token: str,
        account_id: str,
        account_email: str,
        expires_at: int | None = None,
        refresh_token: str | None = None,
        request: Request | None = None,
        *,
        associate_by_email: bool = False,
        is_verified_by_default: bool = False,
    ) -> AppUser:
        """Sign in with Google, creating or linking the account as fastapi-users does.

        An account created here has its email verified and no password set.

        Raises:
            HTTPException: 400 OAUTH_USER_ALREADY_EXISTS when the email belongs to an
                unverified registration, which linking would hand to the Google user.
        """
        created = False
        try:
            await self.get_by_oauth_account(oauth_name, account_id)
        except exceptions.UserNotExists:
            existing = await self.user_db.get_by_email(account_email)
            if existing is not None and existing.email_verified_at is None:
                # Linking would hand an unverified registration to whoever signs in
                # with Google, so the registration's creator would keep its password.
                raise _already_exists() from None
            created = existing is None
        if created:
            await self._helper.prepare_generated()
        user = await super().oauth_callback(
            oauth_name,
            access_token,
            account_id,
            account_email,
            expires_at,
            refresh_token,
            request,
            associate_by_email=associate_by_email,
            is_verified_by_default=is_verified_by_default,
        )
        if created:
            user = await self.user_db.update(
                user, {"email_verified_at": datetime.now(UTC), "password_set": False}
            )
        return user

    @override
    async def oauth_associate_callback(
        self,
        user: AppUser,
        oauth_name: str,
        access_token: str,
        account_id: str,
        account_email: str,
        expires_at: int | None = None,
        refresh_token: str | None = None,
        request: Request | None = None,
    ) -> AppUser:
        """Link a Google account to the signed-in `user`.

        An account without an email takes the Google address as its verified email.

        Raises:
            HTTPException: 400 OAUTH_USER_ALREADY_EXISTS when the Google account or its
                email already belongs to another user.
        """
        try:
            owner = await self.get_by_oauth_account(oauth_name, account_id)
        except exceptions.UserNotExists:
            owner = None
        if owner is not None and owner.id != user.id:
            raise _already_exists()
        adopt_email = not user.email
        if adopt_email:
            other = await self.user_db.get_by_email(account_email)
            if other is not None and other.id != user.id:
                raise _already_exists()
        user = await super().oauth_associate_callback(
            user,
            oauth_name,
            access_token,
            account_id,
            account_email,
            expires_at,
            refresh_token,
            request,
        )
        if adopt_email:
            # Google verified this address; a phone-only account takes it as its email.
            user = await self.user_db.update(
                user,
                {
                    "email": account_email.lower(),
                    "email_verified_at": datetime.now(UTC),
                    "is_verified": True,
                },
            )
        return user


class TrackedDatabaseStrategy(DatabaseStrategy[AppUser, uuid.UUID, AppAccessToken]):
    """DatabaseStrategy that records the device and last use of each session."""

    def __init__(
        self,
        database: SessionDatabase,
        lifetime_seconds: int,
        *,
        user_agent: str,
        ip_address: str,
    ) -> None:
        """Record `user_agent` and `ip_address`, cut to column size, on new sessions."""
        super().__init__(database, lifetime_seconds=lifetime_seconds)
        self._user_agent = user_agent[:255]
        self._ip_address = ip_address[:45]

    @override
    def _create_access_token_dict(self, user: AppUser) -> dict[str, Any]:
        values = super()._create_access_token_dict(user)
        values.update(
            user_agent=self._user_agent,
            ip_address=self._ip_address,
            last_used_at=datetime.now(UTC),
        )
        return values

    @override
    async def read_token(
        self, token: str | None, user_manager: BaseUserManager[AppUser, uuid.UUID]
    ) -> AppUser | None:
        """The user of a live session token; None for a missing, expired or orphan one.

        Updates the session's `last_used_at` when older than SESSION_TOUCH_INTERVAL.
        """
        if token is None:
            return None
        now = datetime.now(UTC)
        max_age = (
            now - timedelta(seconds=self.lifetime_seconds)
            if self.lifetime_seconds
            else None
        )
        access_token = await self.database.get_by_token(token, max_age)
        if access_token is None:
            return None
        try:
            user = await user_manager.get(user_manager.parse_id(access_token.user_id))
        except (exceptions.UserNotExists, exceptions.InvalidID):
            return None
        last_used = access_token.last_used_at
        if last_used is None or now - last_used > SESSION_TOUCH_INTERVAL:
            await self.database.update(access_token, {"last_used_at": now})
        return user


@dataclass(frozen=True)
class Auth:
    """The fastapi-users objects and settings the API routers need."""

    users: FastAPIUsers[AppUser, uuid.UUID]
    cookie_backend: AuthenticationBackend[AppUser, uuid.UUID]
    current_active_user: Callable[..., Any]
    login_session: Callable[..., Any]
    google: GoogleOAuth2 | None
    secret: str
    frontend_url: str
    cookie_secure: bool


def build_auth(
    settings: AuthSettings,
    resolve_sessions: SessionFactoryResolver,
    *,
    user_db_factory: UserDatabaseFactory,
    session_db_factory: SessionDatabaseFactory,
) -> Auth:
    """Wire fastapi-users: cookie sessions, the user manager and optional Google OAuth.

    `resolve_sessions` gives the session factory of the app serving a request; the two
    factories build the user and session databases on a session (the composition root
    knows the tables).

    Raises:
        ValueError: When PHARMA_AUTH__JWT_SECRET is not set.
    """
    secret = settings.require_jwt_secret()

    async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
        async with resolve_sessions(request)() as session:
            yield session

    async def get_user_db(
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> AsyncIterator[UserDatabase]:
        yield user_db_factory(session)

    async def get_access_token_db(
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> AsyncIterator[SessionDatabase]:
        yield session_db_factory(session)

    async def get_user_manager(
        request: Request,
        user_db: Annotated[UserDatabase, Depends(get_user_db)],
    ) -> AsyncIterator[UserManager]:
        container = getattr(request.app.state, "container", None)
        account = getattr(container, "account", None)
        gate = _password_gate(container)
        yield UserManager(
            user_db,
            secret,
            gate=gate,
            account=account if isinstance(account, AccountService) else None,
            request=request,
        )

    def get_session_strategy(
        request: Request,
        access_tokens: Annotated[SessionDatabase, Depends(get_access_token_db)],
    ) -> TrackedDatabaseStrategy:
        return TrackedDatabaseStrategy(
            access_tokens,
            settings.session_lifetime_seconds,
            user_agent=request.headers.get("user-agent", ""),
            ip_address=_client_ip(request) or "",
        )

    cookie_backend = AuthenticationBackend(
        name="cookie",
        transport=CookieTransport(
            cookie_name=SESSION_COOKIE_NAME,
            cookie_max_age=settings.session_lifetime_seconds,
            cookie_secure=settings.cookie_secure,
            cookie_httponly=True,
            cookie_samesite="lax",
        ),
        get_strategy=get_session_strategy,
    )

    async def get_session_login(
        user_manager: Annotated[UserManager, Depends(get_user_manager)],
        strategy: Annotated[TrackedDatabaseStrategy, Depends(get_session_strategy)],
    ) -> SessionLogin:
        async def login(user_id: uuid.UUID) -> Response:
            user = await user_manager.get(user_id)
            return await cookie_backend.login(strategy, user)

        return login

    # The types of FastAPIUsers come from typings/fastapi_users-stubs (see its docstring).
    users = FastAPIUsers[AppUser, uuid.UUID](
        get_user_manager,
        [cookie_backend],
    )
    current_user = users.current_user(active=True)

    async def current_active_user(
        user: Annotated[AppUser, Depends(current_user)],
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> AppUser:
        """The signed-in user, with the auth connection returned to the pool.

        Authentication is done once the user is loaded; keeping the connection until
        the response ends would pin it for a whole chat stream.
        """
        await session.close()
        return user

    google = None
    if (
        settings.google_enabled
        and settings.google_client_id
        and settings.google_client_secret
    ):
        google = GoogleOAuth2(
            settings.google_client_id, settings.google_client_secret.get_secret_value()
        )
    return Auth(
        users=users,
        cookie_backend=cookie_backend,
        current_active_user=current_active_user,
        login_session=get_session_login,
        google=google,
        secret=secret,
        frontend_url=settings.frontend_url,
        cookie_secure=settings.cookie_secure,
    )


def include_auth_routes(router: APIRouter, auth: Auth) -> None:
    """Mount cookie login, registration and, when enabled, the Google OAuth routes."""
    router.include_router(
        auth.users.get_auth_router(auth.cookie_backend),
        prefix="/auth/cookie",
        tags=["auth"],
    )
    router.include_router(
        auth.users.get_register_router(UserRead, UserCreate),
        prefix="/auth",
        tags=["auth"],
    )
    if auth.google is not None:
        router.include_router(
            auth.users.get_oauth_router(
                auth.google,
                auth.cookie_backend,
                auth.secret,
                redirect_url=f"{auth.frontend_url.rstrip('/')}/auth/google/callback",
                associate_by_email=True,
                is_verified_by_default=True,
                csrf_token_cookie_secure=auth.cookie_secure,
            ),
            prefix="/auth/google",
            tags=["auth"],
        )
        router.include_router(
            auth.users.get_oauth_associate_router(
                auth.google,
                UserRead,
                auth.secret,
                redirect_url=f"{auth.frontend_url.rstrip('/')}/auth/google/link-callback",
                csrf_token_cookie_secure=auth.cookie_secure,
            ),
            prefix="/auth/google/associate",
            tags=["auth"],
        )
