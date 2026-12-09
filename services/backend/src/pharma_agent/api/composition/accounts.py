"""AccountService over Postgres and the configured email and SMS senders."""

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharma_agent.api.composition.notifications import build_email_sender
from pharma_agent.application.account.service import AccountPolicy, AccountService
from pharma_agent.domain.account.ports import EmailSender, SmsSender
from pharma_agent.domain.shared.clock import Clock
from pharma_agent.infra.auth.passwords import FastapiUsersPasswordHasher
from pharma_agent.infra.notifications.sms import LogSmsSender
from pharma_agent.infra.persistence.postgres.account_repository import (
    PostgresAccountRepository,
)
from pharma_agent.infra.persistence.postgres.one_time_codes import (
    PostgresOneTimeCodeStore,
)
from pharma_agent.infra.persistence.postgres.organization_repository import (
    PostgresOrganizationRepository,
)
from pharma_agent.infra.persistence.postgres.rate_limiter import (
    PostgresRateLimiter,
)
from pharma_agent.infra.persistence.postgres.session_store import (
    PostgresSessionStore,
)
from pharma_agent.shared.settings import Settings


def account_policy(settings: Settings) -> AccountPolicy:
    """The account rules taken from auth and SMS settings.

    Raises:
        ValueError: When PHARMA_AUTH__OTP_SECRET is not set.
    """
    return AccountPolicy(
        otp_secret=settings.auth.require_otp_secret(),
        allowed_sms_regions=frozenset(settings.sms.allowed_country_codes),
        sends_per_ip_per_hour=settings.auth.code_sends_per_ip_per_hour,
        login_failures_per_window=settings.auth.login_failures_per_window,
        sms_enabled=settings.sms.provider != "none",
        google_enabled=settings.auth.google_enabled,
    )


def build_account_service(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    *,
    clock: Clock,
    password_gate: asyncio.Semaphore,
    email: EmailSender | None = None,
    sms: SmsSender | None = None,
) -> AccountService:
    """Build the AccountService over Postgres.

    `password_gate` bounds password hashing and is shared with the auth glue. `email` and `sms` replace the senders built from settings; without `sms` codes go to
    the log.
    """
    return AccountService(
        accounts=PostgresAccountRepository(sessions),
        codes=PostgresOneTimeCodeStore(sessions),
        limiter=PostgresRateLimiter(sessions, clock),
        email=email if email is not None else build_email_sender(settings.email),
        # The only SMS sender so far; PHARMA_SMS__PROVIDER=none turns phone sign-in off.
        sms=sms if sms is not None else LogSmsSender(),
        hasher=FastapiUsersPasswordHasher(password_gate),
        sessions=PostgresSessionStore(
            sessions,
            lifetime_seconds=settings.auth.session_lifetime_seconds,
            clock=clock,
        ),
        clock=clock,
        policy=account_policy(settings),
        memberships=PostgresOrganizationRepository(sessions),
    )
