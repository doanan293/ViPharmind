import uuid
from collections.abc import Callable

import pytest

from pharma_agent.application.errors import InvalidInput
from pharma_agent.application.organizations.errors import (
    ForbiddenRole,
    LastOwner,
    MemberNotFound,
    OrganizationNameInvalid,
    OrganizationNotFound,
)
from pharma_agent.application.organizations.service import OrganizationService
from pharma_agent.domain.access.models import Role
from pharma_agent.domain.audit.models import AuditAction
from pharma_agent.domain.organizations.models import Organization
from tests.account_fakes import START, MutableClock
from tests.organization_fakes import (
    InMemoryAuditLog,
    InMemoryOrganizations,
    InMemoryTransactions,
    actor,
)


class Fakes:
    def __init__(self) -> None:
        self.organizations = InMemoryOrganizations()
        self.audit = InMemoryAuditLog()
        self.clock = MutableClock()


def build() -> tuple[OrganizationService, Fakes, uuid.UUID]:
    fakes = Fakes()
    service = OrganizationService(
        organizations=fakes.organizations,
        audit=fakes.audit,
        tx=InMemoryTransactions(),
        clock=fakes.clock,
    )
    return service, fakes, uuid.uuid4()


async def test_creator_is_the_first_owner_and_sees_the_org() -> None:
    service, fakes, me = build()
    view = await service.create(actor(me), "  Khoa Dược ")
    assert view.name == "Khoa Dược"
    assert view.role is Role.OWNER and view.member_count == 1
    assert [v.id for v in await service.list_mine(actor(me))] == [view.id]
    assert fakes.audit.actions() == [AuditAction.ORGANIZATION_CREATED]


async def test_names_are_validated() -> None:
    service, _, me = build()
    with pytest.raises(OrganizationNameInvalid):
        await service.create(actor(me), "   ")


async def test_outsiders_get_404_and_members_get_403() -> None:
    service, fakes, me = build()
    org = await service.create(actor(me), "Org")
    with pytest.raises(OrganizationNotFound):
        await service.get(actor(uuid.uuid4()), org.id)
    with pytest.raises(OrganizationNotFound):
        await service.get(actor(me), uuid.uuid4())
    member = uuid.uuid4()
    fakes.organizations.seed_member(org.id, member, Role.MEMBER)
    as_member = actor(member, {org.id: Role.MEMBER})
    assert (await service.get(as_member, org.id)).role is Role.MEMBER
    with pytest.raises(ForbiddenRole):
        await service.rename(as_member, org.id, "X")


async def test_superadmin_sees_any_org_without_a_role() -> None:
    service, _, me = build()
    org = await service.create(actor(me), "Org")
    admin = actor(uuid.uuid4(), superadmin=True)
    view = await service.get(admin, org.id)
    assert view.role is None and view.member_count == 1


async def test_owner_changes_roles_and_removes_members() -> None:
    service, fakes, me = build()
    org = await service.create(actor(me), "Org")
    owner = actor(me, {org.id: Role.OWNER})
    other = uuid.uuid4()
    fakes.organizations.seed_member(org.id, other, Role.MEMBER)
    await service.set_role(owner, org.id, other, Role.EDITOR)
    assert fakes.organizations.role_of(org.id, other) is Role.EDITOR
    await service.remove_member(owner, org.id, other)
    assert fakes.organizations.role_of(org.id, other) is None
    with pytest.raises(MemberNotFound):
        await service.remove_member(owner, org.id, other)
    assert fakes.audit.actions()[-2:] == [
        AuditAction.MEMBER_ROLE_CHANGED,
        AuditAction.MEMBER_REMOVED,
    ]
    changed = fakes.audit.events[-2]
    assert changed.subject_user_id == other
    assert changed.details == {"from": "member", "to": "editor"}


async def test_the_last_owner_cannot_be_demoted_removed_or_leave() -> None:
    service, fakes, me = build()
    org = await service.create(actor(me), "Org")
    owner = actor(me, {org.id: Role.OWNER})
    with pytest.raises(LastOwner):
        await service.set_role(owner, org.id, me, Role.EDITOR)
    with pytest.raises(LastOwner):
        await service.remove_member(owner, org.id, me)
    with pytest.raises(LastOwner):
        await service.leave(owner, org.id)
    fakes.organizations.seed_member(org.id, uuid.uuid4(), Role.OWNER)
    await service.leave(owner, org.id)
    assert fakes.organizations.role_of(org.id, me) is None
    assert fakes.audit.actions()[-1] == AuditAction.MEMBER_LEFT


async def test_outsiders_cannot_leave() -> None:
    service, _, me = build()
    org = await service.create(actor(me), "Org")
    with pytest.raises(OrganizationNotFound):
        await service.leave(actor(uuid.uuid4()), org.id)


async def test_delete_needs_the_exact_name_and_keeps_the_event() -> None:
    service, fakes, me = build()
    org = await service.create(actor(me), "Org")
    owner = actor(me, {org.id: Role.OWNER})
    with pytest.raises(InvalidInput):
        await service.delete(owner, org.id, confirm_name="org")
    await service.delete(owner, org.id, confirm_name="Org")
    assert await fakes.organizations.get(org.id) is None
    deleted = fakes.audit.events[-1]
    assert deleted.action is AuditAction.ORGANIZATION_DELETED
    assert deleted.organization_id == org.id and deleted.details == {"name": "Org"}


async def test_a_failed_change_leaves_no_audit_event() -> None:
    service, fakes, me = build()
    org = await service.create(actor(me), "Org")
    fakes.organizations.fail_next = True
    with pytest.raises(RuntimeError):
        await service.rename(actor(me, {org.id: Role.OWNER}), org.id, "New")
    assert fakes.audit.actions() == [AuditAction.ORGANIZATION_CREATED]


async def test_members_are_listed_for_members_only() -> None:
    service, _, me = build()
    org = await service.create(actor(me), "Org")
    members = await service.members(actor(me, {org.id: Role.OWNER}), org.id)
    assert [(m.user_id, m.role) for m in members] == [(me, Role.OWNER)]
    with pytest.raises(OrganizationNotFound):
        await service.members(actor(uuid.uuid4()), org.id)


async def test_listing_organizations_counts_members_in_one_query() -> None:
    service, fakes, me = build()
    for name in ("A", "B", "C"):
        await service.create(actor(me), name)
    fakes.organizations.member_counts_calls = 0
    views = await service.list_mine(actor(me))
    assert [v.member_count for v in views] == [1, 1, 1]
    assert fakes.organizations.member_counts_calls == 1


async def test_removing_a_member_who_already_left_is_reported() -> None:
    service, fakes, me = build()
    org = await service.create(actor(me), "Org")
    other = uuid.uuid4()
    fakes.organizations.seed_member(org.id, other, Role.MEMBER)
    fakes.organizations.removal_finds_nobody = True
    with pytest.raises(MemberNotFound):
        await service.remove_member(actor(me, {org.id: Role.OWNER}), org.id, other)
    assert fakes.audit.actions() == [AuditAction.ORGANIZATION_CREATED]


def add_organization(fakes: Fakes, organization_id: uuid.UUID) -> None:
    fakes.organizations.organizations[organization_id] = Organization(
        organization_id, "Org", None, None, START, START
    )


def build_with_race(
    on_begin: Callable[[], None],
) -> tuple[OrganizationService, Fakes]:
    fakes = Fakes()
    service = OrganizationService(
        organizations=fakes.organizations,
        audit=fakes.audit,
        tx=InMemoryTransactions(on_begin),
        clock=fakes.clock,
    )
    return service, fakes


async def test_a_role_changed_just_before_the_write_is_judged_on_its_new_value() -> (
    None
):
    first, second, org = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    holder: list[InMemoryOrganizations] = []

    def second_is_demoted() -> None:
        holder[0].seed_member(org, second, Role.EDITOR)

    service, fakes = build_with_race(second_is_demoted)
    holder.append(fakes.organizations)
    add_organization(fakes, org)
    fakes.organizations.seed_member(org, first, Role.OWNER)
    fakes.organizations.seed_member(org, second, Role.OWNER)
    owner = actor(first, {org: Role.OWNER})
    # Another request already made `second` an editor: this one finds nothing to change.
    await service.set_role(owner, org, second, Role.EDITOR)
    assert fakes.audit.actions() == []


async def test_leaving_counts_owners_after_a_concurrent_demotion() -> None:
    first, second, org = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    holder: list[InMemoryOrganizations] = []

    def second_is_demoted() -> None:
        holder[0].seed_member(org, second, Role.EDITOR)

    service, fakes = build_with_race(second_is_demoted)
    holder.append(fakes.organizations)
    add_organization(fakes, org)
    fakes.organizations.seed_member(org, first, Role.OWNER)
    fakes.organizations.seed_member(org, second, Role.OWNER)
    with pytest.raises(LastOwner):
        await service.leave(actor(first, {org: Role.OWNER}), org)
    assert fakes.organizations.role_of(org, first) is Role.OWNER


async def test_removing_a_member_who_is_gone_by_write_time_is_reported() -> None:
    first, gone, org = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    holder: list[InMemoryOrganizations] = []

    def member_left() -> None:
        holder[0].memberships[org].pop(gone, None)

    service, fakes = build_with_race(member_left)
    holder.append(fakes.organizations)
    add_organization(fakes, org)
    fakes.organizations.seed_member(org, first, Role.OWNER)
    fakes.organizations.seed_member(org, gone, Role.MEMBER)
    with pytest.raises(MemberNotFound):
        await service.remove_member(actor(first, {org: Role.OWNER}), org, gone)
