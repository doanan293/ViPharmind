"""Account and quota administration for superadmins.

Reading conversations, collections and jobs goes through the services that own them; the
API checks the superadmin flag before calling those.
"""

import uuid
from datetime import datetime
from enum import Enum, auto

from pydantic import BaseModel

from pharma_agent.application.errors import (
    AccountNotFound,
    ForbiddenRole,
    InvalidInput,
    OrganizationNotFound,
)
from pharma_agent.application.pagination import decode_cursor, encode_cursor
from pharma_agent.domain.access.models import Actor
from pharma_agent.domain.account.models import AccountUser
from pharma_agent.domain.account.ports import AccountAdmin, SessionStore
from pharma_agent.domain.audit.models import AuditAction, new_event
from pharma_agent.domain.audit.ports import AuditLog
from pharma_agent.domain.organizations.models import Organization
from pharma_agent.domain.organizations.ports import OrganizationRepository
from pharma_agent.domain.shared.clock import Clock
from pharma_agent.domain.shared.transaction import Transaction, TransactionFactory


class Unset(Enum):
    """Marks a quota the caller left out, as opposed to None, which restores the default."""

    UNSET = auto()


UNSET = Unset.UNSET
type QuotaChange = int | Unset | None


def _chosen(change: QuotaChange, current: int | None) -> int | None:
    """The new quota: `current` when `change` is UNSET, else `change`."""
    return current if isinstance(change, Unset) else change


class AdminUserView(BaseModel):
    """An account as the console shows it; a None quota uses the configured default."""

    id: uuid.UUID
    email: str | None
    phone_number: str | None
    display_name: str
    is_active: bool
    is_superadmin: bool
    created_at: datetime | None
    text_quota_bytes: int | None
    collection_quota: int | None

    @classmethod
    def of(cls, user: AccountUser) -> "AdminUserView":
        """Build the console view of an account."""
        return cls(
            id=user.id,
            email=user.email,
            phone_number=user.phone_number,
            display_name=user.display_name,
            is_active=user.is_active,
            is_superadmin=user.is_superuser,
            created_at=user.created_at,
            text_quota_bytes=user.text_quota_bytes,
            collection_quota=user.collection_quota,
        )


class AdminUserPage(BaseModel):
    """One page of accounts, newest first; `next_cursor` is None on the last page."""

    items: list[AdminUserView]
    next_cursor: str | None


class AdminOrganizationView(BaseModel):
    """An organization as the console shows it; a None quota uses the configured default."""

    id: uuid.UUID
    name: str
    member_count: int
    text_quota_bytes: int | None
    collection_quota: int | None
    created_at: datetime


class AdminOrganizationPage(BaseModel):
    """One page of organizations, newest first; `next_cursor` is None on the last page."""

    items: list[AdminOrganizationView]
    next_cursor: str | None


class AdminService:
    """Superadmin console: accounts, their active flag, and user and organization quotas."""

    def __init__(
        self,
        *,
        accounts: AccountAdmin,
        organizations: OrganizationRepository,
        sessions: SessionStore,
        audit: AuditLog,
        tx: TransactionFactory,
        clock: Clock,
    ) -> None:
        """Wire the service to its repositories, the audit log, transactions and the clock."""
        self._accounts = accounts
        self._organizations = organizations
        self._sessions = sessions
        self._audit = audit
        self._tx = tx
        self._clock = clock

    @staticmethod
    def _require(actor: Actor) -> None:
        if not actor.is_superadmin:
            raise ForbiddenRole("only superadmins use the console")

    async def _user(self, user_id: uuid.UUID) -> AccountUser:
        user = await self._accounts.get(user_id)
        if user is None:
            raise AccountNotFound(str(user_id))
        return user

    async def get_user(self, actor: Actor, user_id: uuid.UUID) -> AdminUserView:
        """Return one account.

        Raises:
            ForbiddenRole: If the actor is not a superadmin.
            AccountNotFound: If the user does not exist.
        """
        self._require(actor)
        return AdminUserView.of(await self._user(user_id))

    async def users(
        self, actor: Actor, *, query: str | None, limit: int, cursor: str | None
    ) -> AdminUserPage:
        """Return a page of accounts, newest first; `query` matches email, phone or name.

        Raises:
            ForbiddenRole: If the actor is not a superadmin.
        """
        self._require(actor)
        rows = await self._accounts.search(
            query.strip() if query else None,
            limit=limit + 1,
            cursor=None if cursor is None else decode_cursor(cursor),
        )
        items = rows[:limit]
        last = items[-1] if items else None
        next_cursor = (
            encode_cursor(last.created_at, last.id.hex)
            if len(rows) > limit and last is not None and last.created_at is not None
            else None
        )
        return AdminUserPage(
            items=[AdminUserView.of(user) for user in items], next_cursor=next_cursor
        )

    async def set_user_active(
        self, actor: Actor, user_id: uuid.UUID, *, active: bool
    ) -> AdminUserView:
        """Enable or disable an account, and audit it.

        Raises:
            ForbiddenRole: If the actor is not a superadmin.
            InvalidInput: If the actor tries to disable their own account.
            AccountNotFound: If the user does not exist.
        """
        return await self.update_user(actor, user_id, is_active=active)

    async def set_user_quotas(
        self,
        actor: Actor,
        user_id: uuid.UUID,
        *,
        text_quota_bytes: int | None,
        collection_quota: int | None,
    ) -> AdminUserView:
        """Set an account's quota overrides (None uses the default), and audit it.

        Raises:
            ForbiddenRole: If the actor is not a superadmin.
            AccountNotFound: If the user does not exist.
        """
        return await self.update_user(
            actor,
            user_id,
            text_quota_bytes=text_quota_bytes,
            collection_quota=collection_quota,
        )

    async def update_user(
        self,
        actor: Actor,
        user_id: uuid.UUID,
        *,
        is_active: bool | None = None,
        text_quota_bytes: QuotaChange = UNSET,
        collection_quota: QuotaChange = UNSET,
    ) -> AdminUserView:
        """Change an account's active flag and quota overrides in one transaction.

        A field left out (`None` for `is_active`, `UNSET` for a quota) stays as it is; a
        quota set to None restores the default. Each change is audited. Disabling also signs
        out every session of the account.

        Raises:
            ForbiddenRole: If the actor is not a superadmin.
            InvalidInput: If the actor tries to disable their own account.
            AccountNotFound: If the user does not exist.
        """
        self._require(actor)
        if user_id == actor.user_id and is_active is False:
            raise InvalidInput("you cannot disable your own account")
        user = await self._user(user_id)
        async with self._tx.begin() as tx:
            if is_active is not None:
                await self._write_active(actor, user_id, active=is_active, tx=tx)
            if not (text_quota_bytes is UNSET and collection_quota is UNSET):
                await self._write_user_quotas(
                    actor,
                    user,
                    text_quota_bytes=text_quota_bytes,
                    collection_quota=collection_quota,
                    tx=tx,
                )
        if is_active is False:
            # A disabled account must not keep a working session anywhere.
            await self._sessions.delete_all(user_id)
        return AdminUserView.of(await self._user(user_id))

    async def _write_active(
        self, actor: Actor, user_id: uuid.UUID, *, active: bool, tx: Transaction
    ) -> None:
        await self._accounts.set_active(user_id, active=active, tx=tx)
        await self._audit.record(
            new_event(
                actor,
                AuditAction.USER_ENABLED if active else AuditAction.USER_DISABLED,
                self._clock.now(),
                subject_user_id=user_id,
            ),
            tx,
        )

    async def _write_user_quotas(
        self,
        actor: Actor,
        user: AccountUser,
        *,
        text_quota_bytes: QuotaChange,
        collection_quota: QuotaChange,
        tx: Transaction,
    ) -> None:
        text = _chosen(text_quota_bytes, user.text_quota_bytes)
        count = _chosen(collection_quota, user.collection_quota)
        await self._accounts.set_quotas(
            user.id, text_quota_bytes=text, collection_quota=count, tx=tx
        )
        await self._audit.record(
            new_event(
                actor,
                AuditAction.QUOTA_CHANGED,
                self._clock.now(),
                subject_user_id=user.id,
                text_quota_bytes=text,
                collection_quota=count,
            ),
            tx,
        )

    @staticmethod
    def _organization_view(
        organization: Organization, member_count: int
    ) -> AdminOrganizationView:
        return AdminOrganizationView(
            id=organization.id,
            name=organization.name,
            member_count=member_count,
            text_quota_bytes=organization.text_quota_bytes,
            collection_quota=organization.collection_quota,
            created_at=organization.created_at,
        )

    async def organizations(
        self, actor: Actor, *, limit: int, cursor: str | None
    ) -> AdminOrganizationPage:
        """Return a page of every organization, newest first, with member counts.

        Raises:
            ForbiddenRole: If the actor is not a superadmin.
        """
        self._require(actor)
        rows = await self._organizations.list_all(
            limit=limit + 1, cursor=None if cursor is None else decode_cursor(cursor)
        )
        items = rows[:limit]
        next_cursor = (
            encode_cursor(items[-1].created_at, items[-1].id.hex)
            if len(rows) > limit
            else None
        )
        counts = await self._organizations.member_counts([o.id for o in items])
        return AdminOrganizationPage(
            items=[self._organization_view(o, counts.get(o.id, 0)) for o in items],
            next_cursor=next_cursor,
        )

    async def set_organization_quotas(
        self,
        actor: Actor,
        organization_id: uuid.UUID,
        *,
        text_quota_bytes: QuotaChange = UNSET,
        collection_quota: QuotaChange = UNSET,
    ) -> AdminOrganizationView:
        """Set an organization's quota overrides, and audit it.

        A quota left out (`UNSET`) stays as it is; None restores the default.

        Raises:
            ForbiddenRole: If the actor is not a superadmin.
            OrganizationNotFound: If the organization does not exist.
        """
        self._require(actor)
        current = await self._organizations.get(organization_id)
        if current is None:
            raise OrganizationNotFound(str(organization_id))
        text = _chosen(text_quota_bytes, current.text_quota_bytes)
        count = _chosen(collection_quota, current.collection_quota)
        async with self._tx.begin() as tx:
            await self._organizations.set_quotas(
                organization_id,
                text_quota_bytes=text,
                collection_quota=count,
                now=self._clock.now(),
                tx=tx,
            )
            await self._audit.record(
                new_event(
                    actor,
                    AuditAction.QUOTA_CHANGED,
                    self._clock.now(),
                    organization_id=organization_id,
                    text_quota_bytes=text,
                    collection_quota=count,
                ),
                tx,
            )
        organization = await self._organizations.get(organization_id)
        if organization is None:  # deleted concurrently after the update
            raise OrganizationNotFound(str(organization_id))
        return self._organization_view(
            organization, await self._organizations.member_count(organization_id)
        )
