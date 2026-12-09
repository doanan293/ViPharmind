"""Email invitations to an organization (spec §2, §3).

Owners and editors send at once. A member's invitation waits until an owner or editor
approves it; only then is a token made and the email sent. Tokens are stored hashed.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime

from pydantic import BaseModel

from pharma_agent.application.errors import DeliveryFailed
from pharma_agent.application.mail import Locale
from pharma_agent.application.organizations.errors import (
    AlreadyMember,
    ForbiddenRole,
    InvitationAlreadyOpen,
    InvitationDeliveryFailed,
    InvitationEmailMismatch,
    InvitationExpired,
    InvitationNotFound,
    InvitationNotPending,
    OrganizationNotFound,
)
from pharma_agent.application.organizations.messages import invitation_email
from pharma_agent.application.organizations.service import OrganizationView
from pharma_agent.application.shared.limits import HOUR, Limit, LimitSlots
from pharma_agent.domain.access import policy
from pharma_agent.domain.access.models import Actor, Role
from pharma_agent.domain.account.models import normalize_email
from pharma_agent.domain.account.ports import (
    AccountRepository,
    DeliveryError,
    EmailSender,
    RateLimiter,
)
from pharma_agent.domain.audit.models import AuditAction, new_event
from pharma_agent.domain.audit.ports import AuditLog
from pharma_agent.domain.organizations.models import (
    INVITATION_TTL,
    Invitation,
    InvitationStatus,
    Membership,
    Organization,
    generate_invitation_token,
    invitation_token_hash,
)
from pharma_agent.domain.organizations.ports import (
    InvitationConflict,
    InvitationRepository,
    OrganizationRepository,
)
from pharma_agent.domain.shared.clock import Clock
from pharma_agent.domain.shared.transaction import Transaction, TransactionFactory

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InvitationPolicy:
    """Invitation settings: the frontend URL links point to, and hourly send limits."""

    frontend_url: str
    invites_per_inviter_per_hour: int = 20
    invites_per_email_per_hour: int = 5


class InvitationView(BaseModel):
    """An invitation as the organization sees it; `status` accounts for expiry."""

    id: uuid.UUID
    organization_id: uuid.UUID
    email: str
    role: Role
    status: InvitationStatus
    invited_by: uuid.UUID | None
    invited_by_name: str
    created_at: datetime
    expires_at: datetime | None


class InvitationPreview(BaseModel):
    """What the holder of an invitation link may see about it."""

    organization_name: str
    inviter_name: str
    role: Role
    email_hint: str


def email_hint(email: str) -> str:
    """`an@example.com` -> `a**@example.com`: enough to recognise, not to harvest."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}**@{domain}"


class InvitationService:
    """Invitation use cases, for the organization and for the invited person."""

    def __init__(
        self,
        *,
        organizations: OrganizationRepository,
        invitations: InvitationRepository,
        accounts: AccountRepository,
        audit: AuditLog,
        tx: TransactionFactory,
        email: EmailSender,
        limiter: RateLimiter,
        clock: Clock,
        policy: InvitationPolicy,
    ) -> None:
        """Wire the service to its repositories, audit log, mail sender, limiter and clock."""
        self._organizations = organizations
        self._invitations = invitations
        self._accounts = accounts
        self._audit = audit
        self._tx = tx
        self._email = email
        self._slots = LimitSlots(limiter)
        self._clock = clock
        self._policy = policy

    # Lookups -------------------------------------------------------------------

    async def _organization(
        self, actor: Actor, organization_id: uuid.UUID
    ) -> Organization:
        organization = await self._organizations.get(organization_id)
        if organization is None or not policy.can_view_organization(
            actor, organization_id
        ):
            raise OrganizationNotFound(str(organization_id))
        return organization

    async def _invitation(
        self, organization_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> Invitation:
        invitation = await self._invitations.get(invitation_id)
        if invitation is None or invitation.organization_id != organization_id:
            raise InvitationNotFound(str(invitation_id))
        return invitation

    async def _name_of(self, user_id: uuid.UUID | None) -> str:
        if user_id is None:
            return ""
        user = await self._accounts.get(user_id)
        return "" if user is None else user.label

    def _view(self, invitation: Invitation, inviter_name: str) -> InvitationView:
        return InvitationView(
            id=invitation.id,
            organization_id=invitation.organization_id,
            email=invitation.email,
            role=invitation.role,
            status=invitation.effective_status(self._clock.now()),
            invited_by=invitation.invited_by,
            invited_by_name=inviter_name,
            created_at=invitation.created_at,
            expires_at=invitation.expires_at,
        )

    async def _view_one(self, invitation: Invitation) -> InvitationView:
        return self._view(invitation, await self._name_of(invitation.invited_by))

    # Inside the organization ---------------------------------------------------

    async def list(
        self, actor: Actor, organization_id: uuid.UUID
    ) -> list[InvitationView]:
        """List the organization's invitations; members see only the ones they sent.

        Raises:
            OrganizationNotFound: If it is missing or not visible to the actor.
        """
        await self._organization(actor, organization_id)
        rows = await self._invitations.list_for_organization(organization_id)
        if not policy.can_decide_invitation(actor, organization_id):
            rows = [row for row in rows if row.invited_by == actor.user_id]
        senders = await self._accounts.get_many(
            {row.invited_by for row in rows if row.invited_by is not None}
        )
        return [
            self._view(
                row,
                ""
                if row.invited_by is None or row.invited_by not in senders
                else senders[row.invited_by].label,
            )
            for row in rows
        ]

    async def invite(
        self,
        actor: Actor,
        organization_id: uuid.UUID,
        email: str,
        role: Role,
        *,
        locale: Locale,
    ) -> InvitationView:
        """Invite an email address; a member's invitation waits for approval.

        Otherwise the email is sent at once, in the same transaction as the invitation.

        Raises:
            OrganizationNotFound: If it is missing or not visible to the actor.
            ForbiddenRole: If the actor may not invite with `role`.
            AlreadyMember: If the address belongs to a member.
            InvitationAlreadyOpen: If an invitation to the address is already open.
            RateLimited: If the inviter or the address got too many invitations.
            InvitationDeliveryFailed: If the email could not be sent.
        """
        organization = await self._organization(actor, organization_id)
        if role not in policy.invitable_roles(actor, organization_id):
            raise ForbiddenRole(f"you cannot invite someone as {role.value}")
        address = normalize_email(email)
        existing = await self._accounts.get_by_email(address)
        if existing is not None and organization_id in (
            await self._organizations.memberships_of(existing.id)
        ):
            raise AlreadyMember(f"{address} is already a member")
        if await self._invitations.open_for(organization_id, address) is not None:
            raise InvitationAlreadyOpen(f"an invitation to {address} is already open")
        now = self._clock.now()
        invitation = Invitation(
            id=uuid.uuid4(),
            organization_id=organization_id,
            email=address,
            role=role,
            invited_by=actor.user_id,
            status=InvitationStatus.PENDING_APPROVAL,
            # Replaced with a real token hash when the email is sent.
            token_hash=invitation_token_hash(generate_invitation_token()),
            created_at=now,
            expires_at=None,
            decided_by=None,
            decided_at=None,
        )
        needs_approval = policy.invite_needs_approval(actor, organization_id)

        async def write_created(tx: Transaction) -> None:
            try:
                await self._invitations.create(invitation, tx)
            except InvitationConflict as exc:
                raise InvitationAlreadyOpen(str(exc)) from exc
            await self._audit.record(
                new_event(
                    actor,
                    AuditAction.INVITATION_CREATED,
                    now,
                    organization_id=organization_id,
                    email=address,
                    role=role.value,
                    needs_approval=needs_approval,
                ),
                tx,
            )

        if needs_approval:
            async with self._tx.begin() as tx:
                await write_created(tx)
            return await self._view_one(invitation)
        sent = await self._issue(actor, organization, invitation, locale, write_created)
        return await self._view_one(sent)

    async def _issue(
        self,
        actor: Actor,
        organization: Organization,
        invitation: Invitation,
        locale: Locale,
        write: Callable[[Transaction], Awaitable[None]],
    ) -> Invitation:
        """Store the invitation as sent, then email the link.

        `write` runs first in the transaction (the audit event and any other rows). The
        email goes out only after the commit, so a failed write sends nothing; a failed
        write or delivery gives the limiter slots back.

        Raises:
            RateLimited: If the inviter or the address got too many invitations.
            InvitationDeliveryFailed: If the email could not be sent; the invitation stays sent and
                can be resent.
        """
        taken = await self._slots.take_all(
            [
                Limit(
                    f"invite-by:{actor.user_id}",
                    self._policy.invites_per_inviter_per_hour,
                    HOUR,
                ),
                Limit(
                    f"invite-to:{invitation.email}",
                    self._policy.invites_per_email_per_hour,
                    HOUR,
                ),
            ]
        )
        token = generate_invitation_token()
        sent = replace(
            invitation,
            status=InvitationStatus.SENT,
            token_hash=invitation_token_hash(token),
            expires_at=self._clock.now() + INVITATION_TTL,
        )
        # The slots are held from here until the email is out; any way out before that,
        # a failure or a cancelled request, gives them back.
        try:
            async with self._tx.begin() as tx:
                await write(tx)
                if not await self._invitations.update(
                    sent, tx, expected=invitation.status
                ):
                    raise InvitationNotPending("the invitation changed meanwhile")
            try:
                await self._deliver(actor, organization, sent, token, locale)
            except DeliveryFailed as exc:
                await self._record_failed_delivery(actor, sent)
                raise InvitationDeliveryFailed(
                    "the invitation is saved but not sent: resend it from the list"
                ) from exc
        except BaseException:
            await self._slots.release_all(taken)
            raise
        return sent

    async def _record_failed_delivery(
        self, actor: Actor, invitation: Invitation
    ) -> None:
        """Audit the failed send; a failing audit must not hide the delivery error."""
        try:
            async with self._tx.begin() as tx:
                await self._record(
                    tx, actor, AuditAction.INVITATION_DELIVERY_FAILED, invitation
                )
        except Exception:
            logger.exception("could not audit the failed delivery of an invitation")

    async def _deliver(
        self,
        actor: Actor,
        organization: Organization,
        invitation: Invitation,
        token: str,
        locale: Locale,
    ) -> None:
        link = f"{self._policy.frontend_url.rstrip('/')}/invitations/{token}"
        content = invitation_email(
            organization=organization.name,
            inviter=await self._name_of(actor.user_id),
            role=invitation.role,
            link=link,
            locale=locale,
        )
        try:
            await self._email.send(
                to=invitation.email,
                subject=content.subject,
                text=content.text,
                html=content.html,
            )
        except DeliveryError as exc:
            raise DeliveryFailed("the invitation could not be sent, try again") from exc

    async def _decide(
        self,
        actor: Actor,
        organization_id: uuid.UUID,
        invitation_id: uuid.UUID,
        *,
        expected: frozenset[InvitationStatus],
    ) -> tuple[Organization, Invitation]:
        organization = await self._organization(actor, organization_id)
        invitation = await self._invitation(organization_id, invitation_id)
        if invitation.effective_status(self._clock.now()) not in expected:
            raise InvitationNotPending("the invitation is no longer open")
        return organization, invitation

    async def approve(
        self,
        actor: Actor,
        organization_id: uuid.UUID,
        invitation_id: uuid.UUID,
        *,
        locale: Locale,
    ) -> InvitationView:
        """Approve an invitation that waits for approval and send it.

        Raises:
            OrganizationNotFound: If the organization is missing or not visible to the actor.
            InvitationNotFound: If the invitation is not one of the organization's.
            InvitationNotPending: If it no longer waits for approval.
            ForbiddenRole: If the actor is not an owner or editor.
            RateLimited: If the inviter or the address got too many invitations.
            InvitationDeliveryFailed: If the email could not be sent.
        """
        organization, invitation = await self._decide(
            actor,
            organization_id,
            invitation_id,
            expected=frozenset({InvitationStatus.PENDING_APPROVAL}),
        )
        if not policy.can_decide_invitation(actor, organization_id):
            raise ForbiddenRole("only owners and editors approve invitations")
        now = self._clock.now()
        decided = replace(invitation, decided_by=actor.user_id, decided_at=now)

        async def write(tx: Transaction) -> None:
            await self._record(tx, actor, AuditAction.INVITATION_APPROVED, invitation)

        sent = await self._issue(actor, organization, decided, locale, write)
        return await self._view_one(sent)

    async def reject(
        self, actor: Actor, organization_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> InvitationView:
        """Reject an invitation that waits for approval.

        Raises:
            OrganizationNotFound: If the organization is missing or not visible to the actor.
            InvitationNotFound: If the invitation is not one of the organization's.
            InvitationNotPending: If it no longer waits for approval.
            ForbiddenRole: If the actor is not an owner or editor.
        """
        _, invitation = await self._decide(
            actor,
            organization_id,
            invitation_id,
            expected=frozenset({InvitationStatus.PENDING_APPROVAL}),
        )
        if not policy.can_decide_invitation(actor, organization_id):
            raise ForbiddenRole("only owners and editors reject invitations")
        return await self._close(
            actor,
            invitation,
            InvitationStatus.REJECTED,
            AuditAction.INVITATION_REJECTED,
        )

    async def revoke(
        self, actor: Actor, organization_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> InvitationView:
        """Revoke an invitation that waits for approval or was sent.

        Raises:
            OrganizationNotFound: If the organization is missing or not visible to the actor.
            InvitationNotFound: If the invitation is not one of the organization's.
            InvitationNotPending: If it is no longer open.
            ForbiddenRole: If the actor is neither an owner, an editor nor its sender.
        """
        _, invitation = await self._decide(
            actor,
            organization_id,
            invitation_id,
            expected=frozenset(
                {InvitationStatus.PENDING_APPROVAL, InvitationStatus.SENT}
            ),
        )
        if not policy.can_cancel_invitation(
            actor, organization_id, invited_by=invitation.invited_by
        ):
            raise ForbiddenRole("you cannot revoke this invitation")
        return await self._close(
            actor, invitation, InvitationStatus.REVOKED, AuditAction.INVITATION_REVOKED
        )

    async def resend(
        self,
        actor: Actor,
        organization_id: uuid.UUID,
        invitation_id: uuid.UUID,
        *,
        locale: Locale,
    ) -> InvitationView:
        """Send again with a new token and a new deadline; the old link stops working."""
        organization, invitation = await self._decide(
            actor,
            organization_id,
            invitation_id,
            expected=frozenset({InvitationStatus.SENT, InvitationStatus.EXPIRED}),
        )
        if not policy.can_cancel_invitation(
            actor, organization_id, invited_by=invitation.invited_by
        ):
            raise ForbiddenRole("you cannot resend this invitation")

        async def write(tx: Transaction) -> None:
            await self._record(tx, actor, AuditAction.INVITATION_RESENT, invitation)

        sent = await self._issue(actor, organization, invitation, locale, write)
        return await self._view_one(sent)

    async def _close(
        self,
        actor: Actor,
        invitation: Invitation,
        status: InvitationStatus,
        action: AuditAction,
    ) -> InvitationView:
        closed = replace(
            invitation,
            status=status,
            decided_by=actor.user_id,
            decided_at=self._clock.now(),
        )
        async with self._tx.begin() as tx:
            if not await self._invitations.update(
                closed, tx, expected=invitation.status
            ):
                raise InvitationNotPending("the invitation changed meanwhile")
            await self._record(tx, actor, action, invitation)
        return await self._view_one(closed)

    async def _record(
        self,
        tx: Transaction,
        actor: Actor,
        action: AuditAction,
        invitation: Invitation,
    ) -> None:
        await self._audit.record(
            new_event(
                actor,
                action,
                self._clock.now(),
                organization_id=invitation.organization_id,
                email=invitation.email,
                role=invitation.role.value,
            ),
            tx,
        )

    # The invited person -----------------------------------------------------------

    async def _open_by_token(self, token: str) -> Invitation:
        invitation = await self._invitations.get_by_token_hash(
            invitation_token_hash(token)
        )
        if invitation is None:
            raise InvitationNotFound("the invitation does not exist")
        status = invitation.effective_status(self._clock.now())
        if status is InvitationStatus.EXPIRED:
            raise InvitationExpired("the invitation has expired")
        if status is not InvitationStatus.SENT:
            raise InvitationNotPending("the invitation is no longer open")
        return invitation

    async def preview(self, token: str) -> InvitationPreview:
        """Public: anyone holding the link sees whom it invites, nothing more."""
        try:
            invitation = await self._open_by_token(token)
        except (InvitationExpired, InvitationNotPending) as exc:
            raise InvitationNotFound("the invitation is no longer valid") from exc
        organization = await self._organizations.get(invitation.organization_id)
        if organization is None:
            raise InvitationNotFound("the invitation is no longer valid")
        return InvitationPreview(
            organization_name=organization.name,
            inviter_name=await self._name_of(invitation.invited_by),
            role=invitation.role,
            email_hint=email_hint(invitation.email),
        )

    async def _invitee(self, actor: Actor, invitation: Invitation) -> None:
        user = await self._accounts.get(actor.user_id)
        if user is None or not user.email_verified or user.email != invitation.email:
            raise InvitationEmailMismatch(
                f"this invitation is for {email_hint(invitation.email)}"
            )

    async def accept(self, actor: Actor, token: str) -> OrganizationView:
        """Join the organization with the invitation's role.

        The signed-in user's verified email must be the invited address. A user who is
        already a member keeps their role.

        Raises:
            InvitationNotFound: If the token or its organization does not exist.
            InvitationExpired: If the invitation has expired.
            InvitationNotPending: If it is no longer open.
            InvitationEmailMismatch: If the user's verified email is not the invited one.
        """
        invitation = await self._open_by_token(token)
        await self._invitee(actor, invitation)
        organization = await self._organizations.get(invitation.organization_id)
        if organization is None:
            raise InvitationNotFound("the organization no longer exists")
        now = self._clock.now()
        member = Actor(
            actor.user_id,
            actor.is_superadmin,
            {**actor.memberships, organization.id: invitation.role},
        )
        already = actor.role_in(organization.id) is not None
        accepted = replace(
            invitation,
            status=InvitationStatus.ACCEPTED,
            decided_by=actor.user_id,
            decided_at=now,
        )
        async with self._tx.begin() as tx:
            # Compare-and-set: a revoke or a second accept running at the same time loses.
            if not await self._invitations.update(
                accepted, tx, expected=invitation.status
            ):
                raise InvitationNotPending("the invitation changed meanwhile")
            if not already:
                await self._organizations.add_member(
                    Membership(organization.id, actor.user_id, invitation.role, now), tx
                )
                await self._audit.record(
                    new_event(
                        member,
                        AuditAction.MEMBER_JOINED,
                        now,
                        organization_id=organization.id,
                        subject_user_id=actor.user_id,
                        role=invitation.role.value,
                        via="invitation",
                    ),
                    tx,
                )
        role = actor.role_in(organization.id) or invitation.role
        return OrganizationView(
            id=organization.id,
            name=organization.name,
            role=role,
            member_count=await self._organizations.member_count(organization.id),
            created_at=organization.created_at,
        )

    async def decline(self, actor: Actor, token: str) -> None:
        """Decline the invitation as the invited person.

        Raises:
            InvitationNotFound: If the token does not exist.
            InvitationExpired: If the invitation has expired.
            InvitationNotPending: If it is no longer open.
            InvitationEmailMismatch: If the user's verified email is not the invited one.
        """
        invitation = await self._open_by_token(token)
        await self._invitee(actor, invitation)
        closed = replace(
            invitation,
            status=InvitationStatus.DECLINED,
            decided_by=actor.user_id,
            decided_at=self._clock.now(),
        )
        async with self._tx.begin() as tx:
            if not await self._invitations.update(
                closed, tx, expected=invitation.status
            ):
                raise InvitationNotPending("the invitation changed meanwhile")
            await self._record(tx, actor, AuditAction.INVITATION_DECLINED, invitation)
