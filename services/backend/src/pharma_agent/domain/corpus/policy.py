"""Business limits of collections: title length and the quotas of an owner (spec §2)."""

from dataclasses import dataclass

from pharma_agent.domain.account.models import AccountUser
from pharma_agent.domain.organizations.models import Organization

TITLE_MAX_LENGTH = 200


@dataclass(frozen=True)
class OwnerLimits:
    """What one owner may hold: text characters over all documents, and collections."""

    text_chars: int
    collections: int


@dataclass(frozen=True)
class QuotaPolicy:
    """Defaults of spec §2; users and organizations may carry their own overrides."""

    document_chars: int = 200_000
    documents_per_collection: int = 100
    user_text_bytes: int = 1_000_000
    user_collections: int = 5
    org_text_bytes: int = 5_000_000
    org_collections: int = 20

    def for_organization(self, organization: Organization | None) -> OwnerLimits:
        """The organization's limits: its own overrides first, then the defaults."""
        text = None if organization is None else organization.text_quota_bytes
        count = None if organization is None else organization.collection_quota
        return OwnerLimits(
            text_chars=self.org_text_bytes if text is None else text,
            collections=self.org_collections if count is None else count,
        )

    def for_user(self, user: AccountUser | None) -> OwnerLimits:
        """The user's limits: their own overrides first, then the defaults."""
        text = None if user is None else user.text_quota_bytes
        count = None if user is None else user.collection_quota
        return OwnerLimits(
            text_chars=self.user_text_bytes if text is None else text,
            collections=self.user_collections if count is None else count,
        )
