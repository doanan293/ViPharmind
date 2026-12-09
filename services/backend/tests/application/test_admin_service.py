import uuid
from dataclasses import replace
from datetime import timedelta

import pytest

from pharma_agent.application.admin.service import AdminService
from pharma_agent.application.errors import ForbiddenRole, InvalidInput
from pharma_agent.domain.access.models import Role
from pharma_agent.domain.audit.models import AuditAction
from pharma_agent.domain.organizations.models import Organization
from tests.account_fakes import (
    START,
    InMemoryAccounts,
    InMemorySessions,
    MutableClock,
)
from tests.organization_fakes import (
    InMemoryAccountAdmin,
    InMemoryAuditLog,
    InMemoryOrganizations,
    InMemoryTransactions,
    actor,
)


class World:
    def __init__(self) -> None:
        self.accounts = InMemoryAccounts()
        self.admin_store = InMemoryAccountAdmin(self.accounts)
        self.organizations = InMemoryOrganizations(self.accounts)
        self.sessions = InMemorySessions()
        self.audit = InMemoryAuditLog()
        self.transactions = InMemoryTransactions()
        self.service = AdminService(
            accounts=self.admin_store,
            organizations=self.organizations,
            sessions=self.sessions,
            audit=self.audit,
            tx=self.transactions,
            clock=MutableClock(),
        )
        self.admin = actor(uuid.uuid4(), superadmin=True)


async def test_only_superadmins_use_the_console() -> None:
    w = World()
    with pytest.raises(ForbiddenRole):
        await w.service.users(actor(uuid.uuid4()), query=None, limit=10, cursor=None)


async def test_users_are_searched_and_paged_newest_first() -> None:
    w = World()
    for n in range(3):
        user = w.accounts.add(email=f"user{n}@example.com")
        w.accounts.users[user.id] = replace(
            user, created_at=START + timedelta(minutes=n)
        )
    first = await w.service.users(w.admin, query=None, limit=2, cursor=None)
    assert [u.email for u in first.items] == ["user2@example.com", "user1@example.com"]
    rest = await w.service.users(w.admin, query=None, limit=2, cursor=first.next_cursor)
    assert [u.email for u in rest.items] == ["user0@example.com"]
    found = await w.service.users(w.admin, query="USER1", limit=10, cursor=None)
    assert [u.email for u in found.items] == ["user1@example.com"]


async def test_disabling_ends_every_session_and_is_audited() -> None:
    w = World()
    user = w.accounts.add(email="an@example.com")
    w.sessions.add(user.id, "t1")
    view = await w.service.set_user_active(w.admin, user.id, active=False)
    assert view.is_active is False
    assert await w.sessions.for_user(user.id) == []
    event = w.audit.events[-1]
    assert event.action is AuditAction.USER_DISABLED
    assert event.subject_user_id == user.id and event.actor_was_superadmin
    enabled = await w.service.set_user_active(w.admin, user.id, active=True)
    assert enabled.is_active and w.audit.actions()[-1] is AuditAction.USER_ENABLED


async def test_superadmins_cannot_lock_themselves_out() -> None:
    w = World()
    me = w.accounts.add(email="admin@example.com")
    with pytest.raises(InvalidInput):
        await w.service.set_user_active(
            actor(me.id, superadmin=True), me.id, active=False
        )


async def test_quotas_are_set_per_user_and_organization() -> None:
    w = World()
    user = w.accounts.add(email="an@example.com")
    view = await w.service.set_user_quotas(
        w.admin, user.id, text_quota_bytes=5_000_000, collection_quota=None
    )
    assert (view.text_quota_bytes, view.collection_quota) == (5_000_000, None)
    org = Organization(uuid.uuid4(), "Org", None, None, START, START)
    w.organizations.organizations[org.id] = org
    updated = await w.service.set_organization_quotas(
        w.admin, org.id, text_quota_bytes=None, collection_quota=50
    )
    assert updated.collection_quota == 50
    page = await w.service.organizations(w.admin, limit=10, cursor=None)
    assert [o.id for o in page.items] == [org.id]
    assert [e.action for e in w.audit.events] == [AuditAction.QUOTA_CHANGED] * 2


async def test_changing_one_organization_quota_keeps_the_other() -> None:
    w = World()
    org = Organization(
        uuid.uuid4(),
        "Org",
        text_quota_bytes=500,
        collection_quota=None,
        created_at=START,
        updated_at=START,
    )
    w.organizations.organizations[org.id] = org
    view = await w.service.set_organization_quotas(w.admin, org.id, collection_quota=7)
    assert view.collection_quota == 7 and view.text_quota_bytes == 500
    cleared = await w.service.set_organization_quotas(
        w.admin, org.id, text_quota_bytes=None
    )
    assert cleared.text_quota_bytes is None and cleared.collection_quota == 7


async def test_a_user_update_is_one_transaction_with_one_audit_entry_per_change() -> (
    None
):
    w = World()
    user = w.accounts.add(email="an@example.com")
    w.sessions.add(user.id, "t1")
    commits = w.transactions.commits
    view = await w.service.update_user(
        w.admin, user.id, is_active=False, collection_quota=3
    )
    assert w.transactions.commits == commits + 1
    assert view.is_active is False and view.collection_quota == 3
    assert w.audit.actions() == [AuditAction.USER_DISABLED, AuditAction.QUOTA_CHANGED]
    assert await w.sessions.for_user(user.id) == []


async def test_a_failed_user_update_changes_nothing() -> None:
    w = World()
    user = w.accounts.add(email="an@example.com")
    w.audit.fail_next = True
    with pytest.raises(RuntimeError):
        await w.service.update_user(
            w.admin, user.id, is_active=False, collection_quota=3
        )
    stored = w.accounts.users[user.id]
    assert stored.is_active and stored.collection_quota is None


async def test_organizations_page_counts_members_in_one_query() -> None:
    w = World()
    for n in range(3):
        org = Organization(
            uuid.uuid4(), f"Org {n}", None, None, START + timedelta(minutes=n), START
        )
        w.organizations.organizations[org.id] = org
        w.organizations.seed_member(org.id, uuid.uuid4(), Role.OWNER)
    page = await w.service.organizations(w.admin, limit=10, cursor=None)
    assert [i.member_count for i in page.items] == [1, 1, 1]
    assert w.organizations.member_counts_calls == 1


async def test_the_audit_names_only_the_quotas_a_change_sets() -> None:
    w = World()
    user = w.accounts.add(email="an@example.com")
    await w.service.update_user(w.admin, user.id, collection_quota=3)
    assert w.audit.events[-1].details == {"collection_quota": 3}
