"""Auth wiring: the SQLAlchemy user and session databases behind the fastapi-users glue."""

from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from fastapi_users_db_sqlalchemy.access_token import SQLAlchemyAccessTokenDatabase
from sqlalchemy.ext.asyncio import AsyncSession

from pharma_agent.api.auth.users import (
    Auth,
    SessionDatabase,
    SessionFactoryResolver,
    UserDatabase,
    build_auth,
)
from pharma_agent.infra.persistence.postgres.tables import (
    AccessTokenTable,
    OAuthAccountTable,
    UserTable,
)
from pharma_agent.shared.settings import AuthSettings


def _user_database(session: AsyncSession) -> UserDatabase:
    return SQLAlchemyUserDatabase(session, UserTable, OAuthAccountTable)


def _session_database(session: AsyncSession) -> SessionDatabase:
    return SQLAlchemyAccessTokenDatabase(session, AccessTokenTable)


def wire_auth(settings: AuthSettings, resolve_sessions: SessionFactoryResolver) -> Auth:
    """`build_auth` over the Postgres tables."""
    return build_auth(
        settings,
        resolve_sessions,
        user_db_factory=_user_database,
        session_db_factory=_session_database,
    )
