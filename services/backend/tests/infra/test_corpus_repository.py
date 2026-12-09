import uuid
from collections.abc import AsyncGenerator
from datetime import timedelta

import pytest
from sqlalchemy import ColumnElement, func, select, text

from pharma_agent.domain.corpus.models import (
    CorpusSnapshot,
    PurgeResult,
    ReleaseStats,
    ReleaseStatus,
    build_snapshot,
)
from pharma_agent.domain.corpus.ports import CorpusRepository
from pharma_agent.infra.persistence.postgres.corpus_repository import (
    PostgresCorpusRepository,
)
from pharma_agent.infra.persistence.postgres.corpus_tables import (
    ChunkVersionTable,
    DocumentTable,
    ReleaseChunkTable,
    ReleaseTable,
    SectionTable,
)
from pharma_agent.infra.persistence.postgres.database import Database
from pharma_agent.infra.persistence.postgres.tables import Base
from tests.corpus_fixtures import (
    DOSAGE_SECTION,
    LEAFLET_SECTION,
    small_bundle,
    with_section_text,
)
from tests.fakes import FAKE_EMBEDDING_MODEL, NOW

pytestmark = pytest.mark.integration


@pytest.fixture
async def database(migrated_dsn: str) -> AsyncGenerator[Database]:
    db = Database(migrated_dsn, pool_size=2)
    async with db.engine.begin() as connection:
        await connection.execute(text("TRUNCATE corpus.collections CASCADE"))
    yield db
    await db.dispose()


def edited_snapshot() -> CorpusSnapshot:
    bundle = with_section_text(small_bundle(), DOSAGE_SECTION, "Ghi chú liều.")
    return build_snapshot(
        with_section_text(bundle, LEAFLET_SECTION, "Ghi chú tờ HDSD.")
    )


async def count(
    database: Database, table: type[Base], *conditions: ColumnElement[bool]
) -> int:
    """Count the rows of a corpus table that match every condition.

    Args:
        database: The database to query.
        table: The mapped table to count.
        *conditions: Optional filters, combined with AND.

    Returns:
        The number of matching rows.
    """
    async with database.engine.connect() as connection:
        result = await connection.execute(
            select(func.count()).select_from(table).where(*conditions)
        )
        return result.scalar_one()


async def test_stage_release_writes_every_row_once(database: Database) -> None:
    repository: CorpusRepository = PostgresCorpusRepository(database.sessions)
    snapshot = build_snapshot(small_bundle())
    release_id = uuid.uuid4()

    first = await repository.stage_release(
        snapshot, release_id=release_id, embedding_model=FAKE_EMBEDDING_MODEL, at=NOW
    )
    again = await repository.stage_release(
        snapshot, release_id=release_id, embedding_model=FAKE_EMBEDDING_MODEL, at=NOW
    )

    assert again == first
    assert (first.number, first.status, first.stats) == (
        1,
        ReleaseStatus.BUILDING,
        None,
    )
    assert await repository.get_collection("formulary") == snapshot.collection
    assert await count(database, DocumentTable) == 2
    # A v2 snapshot holds no sections; the table goes in a later migration.
    assert await count(database, SectionTable) == 0
    assert await count(database, ChunkVersionTable) == len(snapshot.chunks)
    assert await count(database, ReleaseChunkTable) == len(snapshot.release_chunks)
    assert await count(
        database, ChunkVersionTable, ChunkVersionTable.colloquial.is_(None)
    ) == sum(chunk.colloquial is None for chunk in snapshot.chunks)
    assert await count(database, ReleaseTable, ReleaseTable.stats.is_(None)) == 1
    async with database.sessions() as session:
        stored_headers = dict(
            (
                await session.execute(
                    select(ChunkVersionTable.id, ChunkVersionTable.context_header)
                )
            )
            .tuples()
            .all()
        )
    assert stored_headers == {
        chunk.id: chunk.context_header for chunk in snapshot.chunks
    }
    assert all(stored_headers.values())
    assert (
        await repository.find_release(
            snapshot.collection.id,
            bundle_digest=snapshot.bundle_digest,
            chunker_version=snapshot.chunker_version,
            embedding_model=FAKE_EMBEDDING_MODEL,
        )
        == first
    )
    assert (
        await repository.find_release(
            snapshot.collection.id,
            bundle_digest="f" * 64,
            chunker_version=snapshot.chunker_version,
            embedding_model=FAKE_EMBEDDING_MODEL,
        )
        is None
    )
    assert await repository.get_release(release_id) == first
    assert await repository.get_release(uuid.uuid4()) is None


async def test_second_release_shares_unchanged_chunk_versions(
    database: Database,
) -> None:
    repository = PostgresCorpusRepository(database.sessions)
    old, new = build_snapshot(small_bundle()), edited_snapshot()
    r1 = await repository.stage_release(
        old, release_id=uuid.uuid4(), embedding_model=FAKE_EMBEDDING_MODEL, at=NOW
    )
    r2 = await repository.stage_release(
        new, release_id=uuid.uuid4(), embedding_model=FAKE_EMBEDDING_MODEL, at=NOW
    )

    old_ids = {chunk.id for chunk in old.chunks}
    new_ids = {chunk.id for chunk in new.chunks}
    assert r2.number == 2
    assert await count(database, ChunkVersionTable) == len(old_ids | new_ids)
    assert await count(database, ReleaseChunkTable) == len(old.release_chunks) + len(
        new.release_chunks
    )

    items = {
        item.chunk_version_id: item for item in await repository.index_items([r2.id])
    }
    assert set(items) == new_ids
    shared = next(iter(old_ids & new_ids))
    fresh = next(iter(new_ids - old_ids))
    assert items[shared].release_ids == sorted([r1.id, r2.id])
    assert items[fresh].release_ids == [r2.id]

    chunk = next(chunk for chunk in new.chunks if chunk.id == fresh)
    assert items[fresh].collection_id == new.collection.id
    assert items[fresh].document_id == chunk.document_id
    assert items[fresh].embedding_text == chunk.embedding_text
    assert items[fresh].embedding_text_sha256 == chunk.embedding_text_sha256
    assert await repository.index_items([]) == []


async def test_mark_ready_publish_and_list(database: Database) -> None:
    repository = PostgresCorpusRepository(database.sessions)
    snapshot = build_snapshot(small_bundle())
    release = await repository.stage_release(
        snapshot, release_id=uuid.uuid4(), embedding_model=FAKE_EMBEDDING_MODEL, at=NOW
    )
    stats = snapshot.stats().model_copy(update={"embeddings_computed": 3})
    await repository.mark_ready(release.id, stats, NOW)
    await repository.publish(release.id, NOW)
    await repository.publish(release.id, NOW + timedelta(hours=1))

    stored = await repository.get_release(release.id)
    assert stored is not None
    assert (stored.status, stored.stats, stored.ready_at, stored.published_at) == (
        ReleaseStatus.READY,
        stats,
        NOW,
        NOW,
    )
    collection = await repository.get_collection("formulary")
    assert collection is not None and collection.current_release_id == release.id

    (summary,) = await repository.list_releases("formulary")
    assert (summary.collection_key, summary.current, summary.chunk_count) == (
        "formulary",
        True,
        len(snapshot.release_chunks),
    )
    assert summary.release == stored
    assert [s.release.id for s in await repository.list_releases(None)] == [release.id]
    assert await repository.list_releases("other") == []
    assert isinstance(stats, ReleaseStats)


async def test_purge_keeps_chunk_versions_protected_by_restrict(
    database: Database,
) -> None:
    repository = PostgresCorpusRepository(database.sessions)
    old, new = build_snapshot(small_bundle()), edited_snapshot()
    r1 = await repository.stage_release(
        old, release_id=uuid.uuid4(), embedding_model=FAKE_EMBEDDING_MODEL, at=NOW
    )
    r2 = await repository.stage_release(
        new, release_id=uuid.uuid4(), embedding_model=FAKE_EMBEDDING_MODEL, at=NOW
    )
    await repository.retire([r1.id], NOW)

    old_only = {c.id for c in old.chunks} - {c.id for c in new.chunks}
    assert len(old_only) >= 2
    orphans = [
        item for item in await repository.index_items([r1.id]) if not item.release_ids
    ]
    assert {item.chunk_version_id for item in orphans} == old_only
    protected = sorted(old_only)[0]

    # Stands in for P6's message_citations: any RESTRICT reference must keep the row.
    async with database.engine.begin() as connection:
        await connection.execute(
            text(
                "CREATE TABLE public.gc_probe_citations (chunk_version_id uuid NOT NULL "
                "REFERENCES corpus.chunk_versions(id) ON DELETE RESTRICT)"
            )
        )
        await connection.execute(
            text("INSERT INTO public.gc_probe_citations VALUES (:id)"),
            {"id": protected},
        )
    try:
        result = await repository.purge_retired(old.collection.id)
        again = await repository.purge_retired(old.collection.id)
    finally:
        async with database.engine.begin() as connection:
            await connection.execute(text("DROP TABLE public.gc_probe_citations"))

    assert result == PurgeResult(
        release_chunks_deleted=len(old.release_chunks),
        chunk_versions_deleted=len(old_only) - 1,
        chunk_versions_kept=1,
    )
    assert (
        await count(database, ChunkVersionTable, ChunkVersionTable.id == protected) == 1
    )
    summaries = {s.release.id: s for s in await repository.list_releases("formulary")}
    assert summaries[r1.id].release.status is ReleaseStatus.RETIRED
    assert summaries[r1.id].release.retired_at == NOW
    assert summaries[r1.id].chunk_count == 0
    assert summaries[r2.id].chunk_count == len(new.release_chunks)
    assert again == PurgeResult(chunk_versions_kept=1)
