import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import override

import pytest
from sqlalchemy import event, insert, text

from pharma_agent.application.organizations.errors import LastOwner
from pharma_agent.application.organizations.service import OrganizationService
from pharma_agent.domain.access.models import Actor, Role
from pharma_agent.domain.audit.models import AuditAction, new_event
from pharma_agent.domain.organizations.models import (
    Invitation,
    InvitationStatus,
    Membership,
    Organization,
)
from pharma_agent.domain.organizations.ports import InvitationConflict
from pharma_agent.domain.shared.transaction import Transaction
from pharma_agent.infra.persistence.postgres.audit_log import PostgresAuditLog
from pharma_agent.infra.persistence.postgres.database import Database
from pharma_agent.infra.persistence.postgres.invitation_repository import (
    PostgresInvitationRepository,
)
from pharma_agent.infra.persistence.postgres.organization_repository import (
    PostgresOrganizationRepository,
)
from pharma_agent.infra.persistence.postgres.tables import UserTable
from pharma_agent.infra.persistence.postgres.transaction import (
    PostgresTransactionFactory,
)
from tests.account_fakes import MutableClock

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 11, 9, 0, tzinfo=UTC)


@pytest.fixture
async def database(migrated_dsn: str) -> AsyncIterator[Database]:
    db = Database(migrated_dsn, pool_size=2)
    async with db.engine.begin() as connection:
        await connection.execute(
            text('TRUNCATE "user", organizations, audit_events CASCADE')
        )
    yield db
    await db.dispose()


async def add_user(db: Database, name: str) -> uuid.UUID:
    user_id = uuid.uuid4()
    async with db.sessions.begin() as session:
        await session.execute(
            insert(UserTable).values(
                id=user_id,
                email=f"{name}-{user_id.hex[:6]}@example.com",
                hashed_password="hash",
                is_active=True,
                is_superuser=False,
                is_verified=True,
                display_name=name,
            )
        )
    return user_id


def organization(name: str = "Khoa Dược") -> Organization:
    return Organization(uuid.uuid4(), name, None, None, NOW, NOW)


def invitation(org: uuid.UUID, by: uuid.UUID, email: str) -> Invitation:
    return Invitation(
        id=uuid.uuid4(),
        organization_id=org,
        email=email,
        role=Role.MEMBER,
        invited_by=by,
        status=InvitationStatus.SENT,
        token_hash=uuid.uuid4().hex,
        created_at=NOW,
        expires_at=NOW + timedelta(days=7),
        decided_by=None,
        decided_at=None,
    )


async def test_members_roles_and_cascade(database: Database) -> None:
    repo = PostgresOrganizationRepository(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    owner, member = await add_user(database, "An"), await add_user(database, "Bình")
    org = organization()
    async with tx.begin() as t:
        await repo.create(org, owner, t)
    async with tx.begin() as t:
        await repo.add_member(Membership(org.id, member, Role.MEMBER, NOW), t)

    assert await repo.get(org.id) == org
    async with tx.begin() as owner_tx:
        assert await repo.owner_count(org.id, owner_tx) == 1
    assert await repo.member_count(org.id) == 2
    assert await repo.memberships_of(member) == {org.id: Role.MEMBER}
    assert await repo.list_for_user(owner) == [(org, Role.OWNER)]
    members = {m.user_id: m for m in await repo.members(org.id)}
    assert members[owner].display_name == "An" and members[owner].role is Role.OWNER

    async with tx.begin() as t:
        await repo.set_role(org.id, member, Role.EDITOR, t)
        await repo.rename(org.id, "Khoa Dược lâm sàng", NOW, t)
    assert (await repo.memberships_of(member))[org.id] is Role.EDITOR
    page = await repo.list_all(limit=10, cursor=None)
    assert [o.name for o in page] == ["Khoa Dược lâm sàng"]

    async with tx.begin() as t:
        assert await repo.remove_member(org.id, member, t)
        assert not await repo.remove_member(org.id, member, t)
    async with tx.begin() as t:
        await repo.delete(org.id, t)
    assert await repo.get(org.id) is None
    assert await repo.memberships_of(owner) == {}


async def test_one_open_invitation_per_email(database: Database) -> None:
    orgs = PostgresOrganizationRepository(database.sessions)
    invitations = PostgresInvitationRepository(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    owner = await add_user(database, "An")
    org = organization()
    async with tx.begin() as t:
        await orgs.create(org, owner, t)
    first = invitation(org.id, owner, "new@example.com")
    async with tx.begin() as t:
        await invitations.create(first, t)
    with pytest.raises(InvitationConflict):
        async with tx.begin() as t:
            await invitations.create(invitation(org.id, owner, "new@example.com"), t)

    assert await invitations.open_for(org.id, "new@example.com") == first
    assert await invitations.get_by_token_hash(first.token_hash) == first
    declined = replace(first, status=InvitationStatus.DECLINED, decided_at=NOW)
    async with tx.begin() as t:
        assert await invitations.update(declined, t, expected=first.status)
    # A second writer that read the open invitation loses: the status moved on.
    async with tx.begin() as t:
        assert not await invitations.update(
            replace(first, status=InvitationStatus.ACCEPTED), t, expected=first.status
        )
    assert await invitations.open_for(org.id, "new@example.com") is None
    assert await invitations.get(first.id) == declined
    assert await invitations.list_for_organization(org.id) == [declined]


async def test_audit_and_change_commit_together(database: Database) -> None:
    repo = PostgresOrganizationRepository(database.sessions)
    audit = PostgresAuditLog(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    owner = await add_user(database, "An")
    org = organization()
    actor = Actor(owner, is_superadmin=False, memberships={org.id: Role.OWNER})
    async with tx.begin() as t:
        await repo.create(org, owner, t)
        await audit.record(
            new_event(
                actor, AuditAction.ORGANIZATION_CREATED, NOW, organization_id=org.id
            ),
            t,
        )
    with pytest.raises(RuntimeError):
        async with tx.begin() as t:
            await repo.rename(org.id, "Renamed", NOW, t)
            await audit.record(
                new_event(
                    actor, AuditAction.ORGANIZATION_RENAMED, NOW, organization_id=org.id
                ),
                t,
            )
            raise RuntimeError("boom")

    stored = await repo.get(org.id)
    assert stored is not None and stored.name == org.name
    events = await audit.for_organization(org.id, limit=10, cursor=None)
    assert [e.action for e in events] == [AuditAction.ORGANIZATION_CREATED]


async def test_audit_pages_newest_first(database: Database) -> None:
    audit = PostgresAuditLog(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    user = await add_user(database, "An")
    actor = Actor(user, is_superadmin=False, memberships={})
    for minutes in range(3):
        async with tx.begin() as t:
            await audit.record(
                new_event(
                    actor,
                    AuditAction.USER_ENABLED,
                    NOW + timedelta(minutes=minutes),
                    subject_user_id=user,
                    n=minutes,
                ),
                t,
            )
    first = await audit.for_user(user, limit=2, cursor=None)
    assert [e.details["n"] for e in first] == [2, 1]
    last = first[-1]
    rest = await audit.for_user(user, limit=2, cursor=(last.occurred_at, last.id.hex))
    assert [e.details["n"] for e in rest] == [0]
    assert len(await audit.all(limit=10, cursor=None)) == 3


class SlowOwnerCountRepository(PostgresOrganizationRepository):
    """Pauses after counting owners, so two requests overlap between check and write."""

    @override
    async def owner_count(self, organization_id: uuid.UUID, tx: Transaction) -> int:
        count = await super().owner_count(organization_id, tx)
        await asyncio.sleep(0.3)
        return count


async def test_two_owners_demoting_each_other_at_once_leave_one_owner(
    database: Database,
) -> None:
    repo = SlowOwnerCountRepository(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    first, second = await add_user(database, "An"), await add_user(database, "Bình")
    org = organization()
    async with tx.begin() as t:
        await repo.create(org, first, t)
        await repo.add_member(Membership(org.id, second, Role.OWNER, NOW), t)
    service = OrganizationService(
        organizations=repo,
        audit=PostgresAuditLog(database.sessions),
        tx=tx,
        clock=MutableClock(),
    )
    owners = {org.id: Role.OWNER}
    results = await asyncio.gather(
        service.set_role(
            Actor(first, is_superadmin=False, memberships=owners),
            org.id,
            second,
            Role.EDITOR,
        ),
        service.set_role(
            Actor(second, is_superadmin=False, memberships=owners),
            org.id,
            first,
            Role.EDITOR,
        ),
        return_exceptions=True,
    )
    failures = [r for r in results if isinstance(r, BaseException)]
    assert len(failures) == 1 and isinstance(failures[0], LastOwner)
    async with tx.begin() as t:
        assert await repo.owner_count(org.id, t) == 1


async def test_member_counts_cover_a_page_of_organizations_at_once(
    database: Database,
) -> None:
    repo = PostgresOrganizationRepository(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    owner, other = await add_user(database, "An"), await add_user(database, "Bình")
    big, small, empty_id = organization("Big"), organization("Small"), uuid.uuid4()
    async with tx.begin() as t:
        await repo.create(big, owner, t)
        await repo.add_member(Membership(big.id, other, Role.MEMBER, NOW), t)
        await repo.create(small, owner, t)
    assert await repo.member_counts([big.id, small.id, empty_id]) == {
        big.id: 2,
        small.id: 1,
        empty_id: 0,
    }


async def test_owner_count_locks_owner_rows_in_one_order(database: Database) -> None:
    repo = PostgresOrganizationRepository(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    owner = await add_user(database, "An")
    org = organization()
    async with tx.begin() as t:
        await repo.create(org, owner, t)
    statements: list[str] = []

    def capture(
        _connection: object,
        _cursor: object,
        statement: str,
        *_rest: object,
    ) -> None:
        statements.append(statement)

    event.listen(database.engine.sync_engine, "before_cursor_execute", capture)
    try:
        async with tx.begin() as t:
            await repo.owner_count(org.id, t)
    finally:
        event.remove(database.engine.sync_engine, "before_cursor_execute", capture)
    [locking] = [s for s in statements if "FOR UPDATE" in s]
    assert "ORDER BY" in locking and locking.index("ORDER BY") < locking.index(
        "FOR UPDATE"
    )


async def test_member_role_reads_the_role_inside_the_transaction(
    database: Database,
) -> None:
    repo = PostgresOrganizationRepository(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    owner = await add_user(database, "An")
    org = organization()
    async with tx.begin() as t:
        await repo.create(org, owner, t)
    async with tx.begin() as t:
        assert await repo.member_role(org.id, owner, t) is Role.OWNER
        assert await repo.member_role(org.id, uuid.uuid4(), t) is None


async def test_concurrent_quota_changes_to_different_quotas_both_stick(
    database: Database,
) -> None:
    repo = PostgresOrganizationRepository(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    owner = await add_user(database, "An")
    org = organization()
    async with tx.begin() as t:
        await repo.create(org, owner, t)

    async def set_text() -> None:
        async with tx.begin() as t:
            await repo.set_quotas(org.id, text_quota_bytes=500, now=NOW, tx=t)
            await asyncio.sleep(0.2)

    async def set_collections() -> None:
        await asyncio.sleep(0.05)
        async with tx.begin() as t:
            await repo.set_quotas(org.id, collection_quota=7, now=NOW, tx=t)

    await asyncio.gather(set_text(), set_collections())
    stored = await repo.get(org.id)
    assert stored is not None
    assert (stored.text_quota_bytes, stored.collection_quota) == (500, 7)
    async with tx.begin() as t:
        await repo.set_quotas(org.id, text_quota_bytes=None, now=NOW, tx=t)
    cleared = await repo.get(org.id)
    assert cleared is not None
    assert (cleared.text_quota_bytes, cleared.collection_quota) == (None, 7)


async def test_names_read_a_page_of_organizations_at_once(database: Database) -> None:
    repo = PostgresOrganizationRepository(database.sessions)
    owner = await add_user(database, "An")
    first, second = organization("Một"), organization("Hai")
    async with PostgresTransactionFactory(database.sessions).begin() as t:
        await repo.create(first, owner, t)
        await repo.create(second, owner, t)
    assert await repo.names([first.id, second.id, uuid.uuid4()]) == {
        first.id: "Một",
        second.id: "Hai",
    }
    assert await repo.names([]) == {}
