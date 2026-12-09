import hmac
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharma_agent.api.auth.client_ip import request_client_ip
from pharma_agent.api.auth.users import (
    SESSION_COOKIE_NAME,
    AppUser,
    Auth,
    SessionLogin,
)
from pharma_agent.api.composition.container import Container
from pharma_agent.application.access.service import Actor
from pharma_agent.application.account.messages import (
    Locale,
    locale_from_accept_language,
)
from pharma_agent.application.account.service import AccountService
from pharma_agent.application.chat.service import ChatService
from pharma_agent.application.errors import (
    AgentUnavailable,
    ServiceNotConfigured,
    ServiceStarting,
)
from pharma_agent.application.maintenance.service import MaintenanceReport

UserIdDependency = Callable[..., Awaitable[str]]


def get_container(request: Request) -> Container:
    container = getattr(request.app.state, "container", None)
    if not isinstance(container, Container):
        raise ServiceStarting("the service is starting")
    return container


ContainerDep = Annotated[Container, Depends(get_container)]


def session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return get_container(request).sessions


def require_chat(container: Container) -> ChatService:
    if container.chat is None:
        raise AgentUnavailable(
            "the agent is not configured (set PHARMA_LLM__DEFAULT__API_KEY)"
        )
    return container.chat


def user_id_dependency(auth: Auth) -> UserIdDependency:
    async def current_user_id(
        user: Annotated[AppUser, Depends(auth.current_active_user)],
    ) -> str:
        return user.id.hex

    return current_user_id


ActorDependency = Callable[..., Awaitable[Actor]]


def verify_cron_caller(request: Request) -> None:
    """Only Vercel Cron, sending `Authorization: Bearer <CRON_SECRET>`, gets through."""
    secret: str | None = request.app.state.cron_secret
    given = request.headers.get("authorization", "")
    if secret is None or not hmac.compare_digest(
        given.encode(), f"Bearer {secret}".encode()
    ):
        raise HTTPException(status_code=401, detail="UNAUTHORIZED")


CronCaller = Annotated[None, Depends(verify_cron_caller)]


def actor_dependency(auth: Auth) -> ActorDependency:
    """Who is acting: the user authentication loaded, memberships read fresh."""

    async def current_actor(
        user: Annotated[AppUser, Depends(auth.current_active_user)],
        container: ContainerDep,
    ) -> Actor:
        return await container.organizations.actors.for_user(
            user.id, is_superuser=user.is_superuser
        )

    return current_actor


def superadmin_dependency(current_actor: ActorDependency) -> ActorDependency:
    """The actor, or 404 for anyone who is not a superadmin: the console stays hidden."""

    async def current_superadmin(
        actor: Annotated[Actor, Depends(current_actor)],
    ) -> Actor:
        if not actor.is_superadmin:
            raise HTTPException(status_code=404, detail="NOT_FOUND")
        return actor

    return current_superadmin


def require_account(container: Container) -> AccountService:
    if container.account is None:
        raise ServiceNotConfigured(
            "accounts are not configured (set PHARMA_AUTH__OTP_SECRET)"
        )
    return container.account


def request_locale(request: Request) -> Locale:
    return locale_from_accept_language(request.headers.get("accept-language"))


def client_ip(request: Request) -> str | None:
    return request_client_ip(request)


def current_session_token(request: Request) -> str | None:
    return request.cookies.get(SESSION_COOKIE_NAME)


RequestLocale = Annotated[Locale, Depends(request_locale)]
ClientIp = Annotated[str | None, Depends(client_ip)]
CurrentSessionToken = Annotated[str | None, Depends(current_session_token)]

__all__ = ["MaintenanceReport", "SessionLogin"]
