"""Resolve who is acting for each request."""

import uuid

from pharma_agent.application.errors import AccountNotFound
from pharma_agent.domain.access.models import Actor, Role
from pharma_agent.domain.account.ports import AccountRepository
from pharma_agent.domain.organizations.ports import OrganizationRepository

__all__ = ["Actor", "ActorResolver", "Role"]


class ActorResolver:
    """Resolves the acting user for a request.

    Reads the user's superadmin flag and memberships fresh on every call, so a role
    change or a removal applies to the very next request.
    """

    def __init__(
        self, accounts: AccountRepository, organizations: OrganizationRepository
    ) -> None:
        """Wire the resolver to the account and organization repositories."""
        self._accounts = accounts
        self._organizations = organizations

    async def resolve(self, user_id: uuid.UUID) -> Actor:
        """Build the actor for a user from their current account and memberships.

        Raises:
            AccountNotFound: If the user does not exist.
        """
        user = await self._accounts.get(user_id)
        if user is None:
            raise AccountNotFound(str(user_id))
        return await self.for_user(user_id, is_superuser=user.is_superuser)

    async def for_user(self, user_id: uuid.UUID, *, is_superuser: bool) -> Actor:
        """Build the actor of a user whose account the caller has just loaded.

        Reads only the memberships, fresh, so a removal still applies to the next request.
        """
        memberships = await self._organizations.memberships_of(user_id)
        return Actor(user_id, is_superuser, memberships)
