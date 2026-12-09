"""The quota of a collection owner, read from its account or organization."""

from pharma_agent.domain.account.ports import AccountRepository
from pharma_agent.domain.corpus.models import CollectionOwner
from pharma_agent.domain.corpus.policy import OwnerLimits, QuotaPolicy
from pharma_agent.domain.organizations.ports import OrganizationRepository


class OwnerQuotas:
    """Reads an owner's overrides and resolves its limits with the quota policy."""

    def __init__(
        self,
        *,
        organizations: OrganizationRepository,
        accounts: AccountRepository,
        policy: QuotaPolicy,
    ) -> None:
        """Read owners through the organization and account repositories."""
        self._organizations = organizations
        self._accounts = accounts
        self._policy = policy

    async def limits(self, owner: CollectionOwner) -> OwnerLimits:
        """The owner's text and collection limits, its overrides first."""
        if owner.organization_id is not None:
            organization = await self._organizations.get(owner.organization_id)
            return self._policy.for_organization(organization)
        user = (
            None if owner.user_id is None else await self._accounts.get(owner.user_id)
        )
        return self._policy.for_user(user)
