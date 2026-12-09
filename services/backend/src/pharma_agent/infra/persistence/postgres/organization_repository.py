"""OrganizationRepository over `organizations` and `organization_members`."""

import uuid
from collections.abc import Collection
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Row,
    Uuid,
    delete,
    func,
    insert,
    literal,
    select,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharma_agent.domain.access.models import Role
from pharma_agent.domain.organizations.models import (
    Membership,
    MemberView,
    Organization,
)
from pharma_agent.domain.shared.transaction import Transaction
from pharma_agent.domain.shared.unset import UNSET, QuotaChange, Unset
from pharma_agent.infra.persistence.postgres.corpus_tables import (
    CollectionTable,
)
from pharma_agent.infra.persistence.postgres.tables import (
    OrganizationMemberTable,
    OrganizationTable,
    UserTable,
)
from pharma_agent.infra.persistence.postgres.transaction import session_of

_org = OrganizationTable.__table__.c
_member = OrganizationMemberTable.__table__.c
_user = UserTable.__table__.c
_collection = CollectionTable.__table__.c


def _organization(
    row: Row[tuple[OrganizationTable]] | OrganizationTable,
) -> Organization:
    record = row if isinstance(row, OrganizationTable) else row[0]
    return Organization(
        id=record.id,
        name=record.name,
        text_quota_bytes=record.text_quota_bytes,
        collection_quota=record.collection_quota,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _given(**changes: QuotaChange) -> dict[str, int | None]:
    """The columns a change names; those left UNSET are not written."""
    return {
        column: value
        for column, value in changes.items()
        if not isinstance(value, Unset)
    }


class PostgresOrganizationRepository:
    """OrganizationRepository over `organizations` and `organization_members`."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Read through sessions from `sessions`; writes use the caller's transaction."""
        self._sessions = sessions

    async def get(self, organization_id: uuid.UUID) -> Organization | None:
        """The organization, or None if there is no such id."""
        async with self._sessions() as session:
            row = await session.get(OrganizationTable, organization_id)
        return None if row is None else _organization(row)

    async def list_for_user(
        self, user_id: uuid.UUID
    ) -> list[tuple[Organization, Role]]:
        """The user's organizations with the user's role in each, ordered by name."""
        query = (
            select(OrganizationTable, _member.role)
            .join(
                OrganizationMemberTable,
                _member.organization_id == _org.id,
            )
            .where(_member.user_id == user_id)
            .order_by(_org.name, _org.id)
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        return [(_organization(org), Role(role)) for org, role in rows]

    async def list_all(
        self, *, limit: int, cursor: tuple[datetime, str] | None
    ) -> list[Organization]:
        """Every organization, newest first, keyset on (created_at, id)."""
        query = select(OrganizationTable).order_by(
            _org.created_at.desc(), _org.id.desc()
        )
        if cursor is not None:
            at, key = cursor
            query = query.where(
                tuple_(_org.created_at, _org.id)
                < tuple_(
                    literal(at, DateTime(timezone=True)),
                    literal(uuid.UUID(hex=key), Uuid()),
                )
            )
        async with self._sessions() as session:
            rows = (await session.scalars(query.limit(limit))).all()
        return [_organization(row) for row in rows]

    async def member_count(self, organization_id: uuid.UUID) -> int:
        """Number of members of the organization."""
        query = select(func.count()).where(_member.organization_id == organization_id)
        async with self._sessions() as session:
            return (await session.execute(query)).scalar_one()

    async def names(
        self, organization_ids: Collection[uuid.UUID]
    ) -> dict[uuid.UUID, str]:
        """Name per organization id, for the ids that exist, in one query."""
        if not organization_ids:
            return {}
        query = select(_org.id, _org.name).where(_org.id.in_(organization_ids))
        async with self._sessions() as session:
            return dict((await session.execute(query)).tuples().all())

    async def member_counts(
        self, organization_ids: Collection[uuid.UUID]
    ) -> dict[uuid.UUID, int]:
        """Number of members per organization id, 0 for an id with none, in one query."""
        if not organization_ids:
            return {}
        query = (
            select(_member.organization_id, func.count())
            .where(_member.organization_id.in_(organization_ids))
            .group_by(_member.organization_id)
        )
        async with self._sessions() as session:
            counts = dict((await session.execute(query)).tuples().all())
        return {i: counts.get(i, 0) for i in organization_ids}

    async def create(
        self, organization: Organization, owner_id: uuid.UUID, tx: Transaction
    ) -> None:
        """Insert the organization with `owner_id` as its first owner, inside `tx`."""
        session = session_of(tx)
        await session.execute(
            insert(OrganizationTable).values(
                id=organization.id,
                name=organization.name,
                text_quota_bytes=organization.text_quota_bytes,
                collection_quota=organization.collection_quota,
                created_at=organization.created_at,
                updated_at=organization.updated_at,
            )
        )
        await session.execute(
            insert(OrganizationMemberTable).values(
                organization_id=organization.id,
                user_id=owner_id,
                role=Role.OWNER.value,
                joined_at=organization.created_at,
            )
        )

    async def rename(
        self, organization_id: uuid.UUID, name: str, now: datetime, tx: Transaction
    ) -> None:
        """Change the organization's name inside `tx`."""
        await session_of(tx).execute(
            update(OrganizationTable)
            .where(_org.id == organization_id)
            .values(name=name, updated_at=now)
        )

    async def set_quotas(
        self,
        organization_id: uuid.UUID,
        *,
        text_quota_bytes: QuotaChange = UNSET,
        collection_quota: QuotaChange = UNSET,
        now: datetime,
        tx: Transaction,
    ) -> None:
        """Change only the quota overrides given, inside `tx`; None uses the default."""
        await session_of(tx).execute(
            update(OrganizationTable)
            .where(_org.id == organization_id)
            .values(
                updated_at=now,
                **_given(
                    text_quota_bytes=text_quota_bytes, collection_quota=collection_quota
                ),
            )
        )

    async def delete(self, organization_id: uuid.UUID, tx: Transaction) -> None:
        """Delete the organization inside `tx`, cascading to its members and invitations.

        Its live collections are only marked deleted (with the database time) and lose their
        current release, so cited chunks survive; `python scripts/corpus.py purge-deleted` cleans
        them up afterwards.
        """
        session = session_of(tx)
        # Collections are deleted softly: cited chunks must survive (spec §4.6).
        # `python scripts/corpus.py purge-deleted` retires and unindexes them afterwards.
        await session.execute(
            update(CollectionTable)
            .where(
                _collection.owner_organization_id == organization_id,
                _collection.deleted_at.is_(None),
            )
            .values(deleted_at=func.now(), current_release_id=None)
        )
        await session.execute(
            delete(OrganizationTable).where(_org.id == organization_id)
        )

    async def members(self, organization_id: uuid.UUID) -> list[MemberView]:
        """The organization's members with their names and roles, longest-standing first."""
        query = (
            select(
                _member.user_id,
                _user.display_name,
                _user.email,
                _member.role,
                _member.joined_at,
            )
            .join(UserTable, _user.id == _member.user_id)
            .where(_member.organization_id == organization_id)
            .order_by(_member.joined_at, _member.user_id)
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        return [
            MemberView(
                user_id=user_id,
                display_name=display_name,
                email=email or None,
                role=Role(role),
                joined_at=joined_at,
            )
            for user_id, display_name, email, role, joined_at in rows
        ]

    async def memberships_of(self, user_id: uuid.UUID) -> dict[uuid.UUID, Role]:
        """Map organization_id -> the user's role, for every organization the user is in."""
        query = select(_member.organization_id, _member.role).where(
            _member.user_id == user_id
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        return {organization_id: Role(role) for organization_id, role in rows}

    async def owner_count(self, organization_id: uuid.UUID, tx: Transaction) -> int:
        """Number of owners, locking their rows (FOR UPDATE) until `tx` ends.

        A concurrent request that changes the same owners waits here, then counts again
        on the committed result.
        """
        query = (
            select(_member.user_id)
            .where(
                _member.organization_id == organization_id,
                _member.role == Role.OWNER.value,
            )
            # One lock order for every transaction, so two of them cannot deadlock.
            .order_by(_member.user_id)
            .with_for_update()
        )
        return len((await session_of(tx).execute(query)).all())

    async def member_role(
        self, organization_id: uuid.UUID, user_id: uuid.UUID, tx: Transaction
    ) -> Role | None:
        """The member's role, or None for a non-member; locks the row (FOR UPDATE)."""
        query = (
            select(_member.role)
            .where(
                _member.organization_id == organization_id,
                _member.user_id == user_id,
            )
            .with_for_update()
        )
        role = (await session_of(tx).execute(query)).scalar_one_or_none()
        return None if role is None else Role(role)

    async def add_member(self, membership: Membership, tx: Transaction) -> None:
        """Insert the membership inside `tx`."""
        await session_of(tx).execute(
            insert(OrganizationMemberTable).values(
                organization_id=membership.organization_id,
                user_id=membership.user_id,
                role=membership.role.value,
                joined_at=membership.joined_at,
            )
        )

    async def set_role(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        role: Role,
        tx: Transaction,
    ) -> None:
        """Change a member's role inside `tx`; does nothing for a non-member."""
        await session_of(tx).execute(
            update(OrganizationMemberTable)
            .where(
                _member.organization_id == organization_id,
                _member.user_id == user_id,
            )
            .values(role=role.value)
        )

    async def remove_member(
        self, organization_id: uuid.UUID, user_id: uuid.UUID, tx: Transaction
    ) -> bool:
        """Delete the membership inside `tx`; False if the user was not a member."""
        result = await session_of(tx).execute(
            delete(OrganizationMemberTable)
            .where(
                _member.organization_id == organization_id,
                _member.user_id == user_id,
            )
            .returning(_member.user_id)
        )
        return result.first() is not None
