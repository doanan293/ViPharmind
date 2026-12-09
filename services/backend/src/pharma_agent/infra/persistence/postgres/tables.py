import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from fastapi_users_db_sqlalchemy import (
    SQLAlchemyBaseOAuthAccountTableUUID,
    SQLAlchemyBaseUserTableUUID,
)
from fastapi_users_db_sqlalchemy.access_token import SQLAlchemyBaseAccessTokenTableUUID
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base whose metadata names constraints and indexes by NAMING_CONVENTION."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class OAuthAccountTable(SQLAlchemyBaseOAuthAccountTableUUID, Base):
    """fastapi-users OAuth accounts (table name `oauth_account`)."""


class UserTable(SQLAlchemyBaseUserTableUUID, Base):
    """fastapi-users users (table name `user`) plus profile and sign-in columns."""

    __table_args__ = (
        CheckConstraint(
            "email IS NOT NULL OR phone_number IS NOT NULL", name="email_or_phone"
        ),
        # Lookups compare lower(email); the plain unique index is case-sensitive.
        Index("uq_user_email_lower", text("lower(email)"), unique=True),
        # The admin user list pages by (created_at, id).
        Index("ix_user_created_id", "created_at", "id"),
    )

    # fastapi-users types `email` as str. Phone-only accounts store NULL, so the column is
    # redeclared nullable at runtime while type checkers keep the base declaration;
    # code that reads it for any account converts with `row.email or None`.
    if not TYPE_CHECKING:
        email = mapped_column(String(320), unique=True, index=True, nullable=True)

    phone_number: Mapped[str | None] = mapped_column(
        String(16), unique=True, index=True, nullable=True
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    phone_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    password_set: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    display_name: Mapped[str] = mapped_column(
        String(120), nullable=False, server_default=""
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Overrides of the default quotas (spec §5.4); NULL uses the configured default.
    text_quota_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    collection_quota: Mapped[int | None] = mapped_column(Integer, nullable=True)
    oauth_accounts: Mapped[list[OAuthAccountTable]] = relationship(lazy="joined")

    @property
    def email_verified(self) -> bool:
        """Whether the email has a verification time."""
        return self.email_verified_at is not None

    @property
    def phone_verified(self) -> bool:
        """Whether the phone number has a verification time."""
        return self.phone_verified_at is not None

    @property
    def google_linked(self) -> bool:
        """Whether a Google OAuth account is linked; reads the eagerly joined `oauth_accounts`."""
        return any(account.oauth_name == "google" for account in self.oauth_accounts)


class AccessTokenTable(SQLAlchemyBaseAccessTokenTableUUID, Base):
    """fastapi-users database sessions behind the `pharma_session` cookie."""

    __tablename__ = "access_tokens"
    # A user's sessions are listed and revoked by user, newest first.
    __table_args__ = (Index("ix_access_tokens_user_created", "user_id", "created_at"),)

    user_agent: Mapped[str] = mapped_column(
        String(255), nullable=False, server_default=""
    )
    ip_address: Mapped[str] = mapped_column(
        String(45), nullable=False, server_default=""
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ConversationTable(Base):
    """A user's conversation with its title and rolling summary."""

    __tablename__ = "conversations"
    __table_args__ = (
        Index("ix_conversations_user_updated_id", "user_id", "updated_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(80), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    turn_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    summarized_turns: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    # NULL: search every collection the user may see; otherwise only these, still
    # filtered by what the user may see at each turn.
    collection_ids: Mapped[list[uuid.UUID] | None] = mapped_column(
        ARRAY(Uuid), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class MessageTable(Base):
    """One user or assistant message of a conversation."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        Index(
            "ix_messages_conversation_created_id",
            "conversation_id",
            "created_at",
            "id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    run_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class MessageCitationTable(Base):
    """A citation of an assistant message; chunk versions and releases are immutable corpus rows."""

    __tablename__ = "message_citations"
    __table_args__ = (
        Index("ix_message_citations_chunk_version_id", "chunk_version_id"),
        Index("ix_message_citations_release_id", "release_id"),
    )

    message_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    index: Mapped[int] = mapped_column(Integer, primary_key=True)
    chunk_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("corpus.chunk_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    release_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("corpus.releases.id", ondelete="RESTRICT"), nullable=False
    )


class FeedbackTable(Base):
    """A user's rating and note on a message; at most one per user and message."""

    __tablename__ = "feedback"
    __table_args__ = (
        UniqueConstraint("user_id", "message_id", name="uq_feedback_user_message"),
        # Feedback is read and cascaded by message; the unique key leads with user_id.
        Index("ix_feedback_message_id", "message_id"),
    )

    feedback_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    rating: Mapped[str] = mapped_column(String(8), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class OneTimeCodeTable(Base):
    """Hashed one-time codes; see domain/account/codes.py."""

    __tablename__ = "one_time_codes"
    __table_args__ = (
        Index("ix_one_time_codes_lookup", "purpose", "destination", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    channel: Mapped[str] = mapped_column(String(8), nullable=False)
    destination: Mapped[str] = mapped_column(String(320), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("user.id", ondelete="CASCADE"), nullable=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RateLimitBucketTable(Base):
    """One counter per key behind domain/account/ports.RateLimiter.

    The window opens at the key's first action and lasts the caller's window length.
    """

    __tablename__ = "rate_limit_buckets"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    count: Mapped[int] = mapped_column(Integer, nullable=False)


class OrganizationTable(Base):
    """An organization with its optional quota overrides; NULL uses the configured default."""

    __tablename__ = "organizations"
    # The admin organization list pages by (created_at, id).
    __table_args__ = (Index("ix_organizations_created_id", "created_at", "id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    text_quota_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    collection_quota: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class OrganizationMemberTable(Base):
    """A user's membership and role in an organization."""

    __tablename__ = "organization_members"
    __table_args__ = (
        CheckConstraint("role IN ('owner', 'editor', 'member')", name="role"),
        Index("ix_organization_members_user_id", "user_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OrganizationInvitationTable(Base):
    """An invitation to join an organization; at most one open per organization and email."""

    __tablename__ = "organization_invitations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_approval', 'sent', 'accepted', 'declined',"
            " 'rejected', 'revoked', 'expired')",
            name="status",
        ),
        CheckConstraint("role IN ('owner', 'editor', 'member')", name="role"),
        Index(
            "uq_organization_invitations_open",
            "organization_id",
            "email",
            unique=True,
            postgresql_where=text("status IN ('pending_approval', 'sent')"),
        ),
        Index("ix_organization_invitations_token_hash", "token_hash", unique=True),
        # The open-invitation index is partial: listing every invitation needs this one.
        Index("ix_organization_invitations_organization_id", "organization_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    # SET NULL: an invitation outlives the account of whoever sent it.
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AuditEventTable(Base):
    """Append-only record of who did what.

    The subject columns carry no foreign keys, so an event outlives the organization, user
    or collection it describes.
    """

    __tablename__ = "audit_events"
    __table_args__ = (
        Index(
            "ix_audit_events_organization_occurred",
            "organization_id",
            "occurred_at",
            "id",
        ),
        Index(
            "ix_audit_events_subject_occurred", "subject_user_id", "occurred_at", "id"
        ),
        Index("ix_audit_events_occurred", "occurred_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    actor_was_superadmin: Mapped[bool] = mapped_column(Boolean, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    subject_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    collection_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
