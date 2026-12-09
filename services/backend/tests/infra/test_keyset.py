import uuid
from datetime import UTC, datetime

from sqlalchemy.dialects import postgresql

from pharma_agent.infra.persistence.postgres.keyset import hex_uuid, older_than
from pharma_agent.infra.persistence.postgres.tables import ConversationTable

AT = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
KEY = uuid.UUID(hex="a" * 32)


def test_older_than_compares_the_row_value_with_the_cursor() -> None:
    condition = older_than(ConversationTable.updated_at, ConversationTable.id, AT, KEY)
    sql = str(condition.compile(dialect=postgresql.dialect()))
    assert sql == (
        "(conversations.updated_at, conversations.id)"
        " < (%(param_1)s, %(param_2)s::UUID)"
    )
    assert condition.compile().params == {"param_1": AT, "param_2": KEY}


def test_hex_uuid_reads_a_hex_key_and_refuses_anything_else() -> None:
    assert hex_uuid("a" * 32) == KEY
    assert hex_uuid("not-a-uuid") is None
