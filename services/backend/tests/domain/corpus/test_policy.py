import uuid
from dataclasses import replace
from datetime import UTC, datetime

from pharma_agent.domain.account.models import AccountUser
from pharma_agent.domain.corpus.policy import OwnerLimits, QuotaPolicy
from pharma_agent.domain.organizations.models import Organization

POLICY = QuotaPolicy(
    user_text_bytes=10, user_collections=1, org_text_bytes=100, org_collections=5
)
USER = AccountUser(
    id=uuid.uuid4(),
    email="u@example.com",
    phone_number=None,
    display_name="",
    email_verified=True,
    phone_verified=False,
    password_set=True,
    google_linked=False,
    is_active=True,
    is_superuser=False,
)


def organization(*, text: int | None, count: int | None) -> Organization:
    return Organization(
        id=uuid.uuid4(),
        name="Org",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
        text_quota_bytes=text,
        collection_quota=count,
    )


def test_an_owner_without_overrides_gets_the_defaults() -> None:
    assert POLICY.for_user(USER) == OwnerLimits(text_chars=10, collections=1)
    assert POLICY.for_user(None) == OwnerLimits(text_chars=10, collections=1)
    assert POLICY.for_organization(None) == OwnerLimits(text_chars=100, collections=5)


def test_overrides_win_over_the_defaults_even_when_zero() -> None:
    user = replace(USER, text_quota_bytes=0, collection_quota=3)
    assert POLICY.for_user(user) == OwnerLimits(text_chars=0, collections=3)
    org = organization(text=7, count=None)
    assert POLICY.for_organization(org) == OwnerLimits(text_chars=7, collections=5)
