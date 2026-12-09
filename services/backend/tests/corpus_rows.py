"""Insert a corpus release straight into the P2 tables, for adapter tests that must not
depend on the import pipeline. Chunks come from the real chunker so ids and headers match."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharma_agent.domain.agent.citations import SNIPPET_CHARS
from pharma_agent.domain.conversation.models import Citation
from pharma_agent.domain.corpus.bundle import (
    BlockKind,
    BlockRecord,
    ChunkRecord,
    ColloquialMappingRecord,
    DocumentKind,
    DocumentRecord,
    GlossaryEntry,
    SectionRecord,
    SourceInfo,
)
from pharma_agent.domain.corpus.chunking import (
    CHUNKER_VERSION,
    chunk_document,
)
from pharma_agent.domain.retrieval.models import Hit
from pharma_agent.domain.shared.text import make_preview
from pharma_agent.infra.persistence.postgres.corpus_tables import (
    ChunkVersionTable,
    CollectionTable,
    DocumentTable,
    ReleaseChunkTable,
    ReleaseTable,
)
from pharma_agent.infra.persistence.postgres.database import Database

NOW = datetime(2026, 9, 13, 8, 0, tzinfo=UTC)
DOSAGE_KEY = "drug:paracetamol:lieu-luong-va-cach-dung"
TABLE_SECTION_KEY = "drug:paracetamol:bang-lieu-theo-can-nang"
LEAFLET_KEY = "leaflet:thuoc-giam-dau:panadol:thong-tin-chi-tiet"
GLOSSARY = [GlossaryEntry(term="paracetamol", vietnamese_expansions=["acetaminophen"])]
MAPPINGS = [
    ColloquialMappingRecord(
        key="panadol",
        aliases=["thuốc hạ sốt"],
        product_names=["Panadol"],
        section_keys=[DOSAGE_KEY],
    )
]


@dataclass(frozen=True)
class SeededRelease:
    collection_id: uuid.UUID
    document_id: uuid.UUID
    release_id: uuid.UUID
    drafts: dict[str, list[ChunkRecord]]


async def reset_corpus(database: Database) -> None:
    """Empty schema `corpus` in the shared migrated database, as P2's tests do."""
    async with database.engine.begin() as connection:
        await connection.execute(text("TRUNCATE corpus.collections CASCADE"))


def long_paragraph(marker: str) -> str:
    """About 2,900 characters: one chunk on its own, since two never fit in
    MAX_CHUNK_CHARS together, so a section of n paragraphs gives n chunks."""
    sentence = "Liều dùng kéo dài cho người lớn theo đúng phác đồ điều trị. "
    return f"Mã đoạn {marker}. " + sentence * 48


def paracetamol_document() -> DocumentRecord:
    return DocumentRecord(
        key="drug:paracetamol",
        kind=DocumentKind.DRUG_MONOGRAPH,
        title="Paracetamol",
        source=SourceInfo(title="Dược thư Quốc gia Việt Nam"),
    )


def dosage_section(
    blocks: int = 3,
    *,
    key: str = DOSAGE_KEY,
    ordinal: int = 1,
    markers: Sequence[str] | None = None,
) -> SectionRecord:
    labels = (
        list(markers)
        if markers is not None
        else [f"kxdoan{i}" for i in range(1, blocks + 1)]
    )
    return SectionRecord(
        key=key,
        document_key="drug:paracetamol",
        heading="Liều lượng và cách dùng",
        context_path=["Liều lượng và cách dùng"],
        ordinal=ordinal,
        start_page=812,
        end_page=813,
        blocks=[
            BlockRecord(
                kind=BlockKind.PROSE,
                markdown=long_paragraph(label),
                start_page=812,
                end_page=813,
            )
            for label in labels
        ],
    )


def table_section() -> SectionRecord:
    return SectionRecord(
        key=TABLE_SECTION_KEY,
        document_key="drug:paracetamol",
        heading="Bảng liều theo cân nặng",
        context_path=["Liều lượng và cách dùng", "Bảng liều theo cân nặng"],
        ordinal=2,
        blocks=[
            BlockRecord(
                kind=BlockKind.TABLE,
                markdown="| Cân nặng | Liều |\n| --- | --- |\n| 10 kg | 150 mg |",
                table_key="bang-1",
            )
        ],
    )


def leaflet_document() -> DocumentRecord:
    return DocumentRecord(
        key="leaflet:thuoc-giam-dau:panadol",
        kind=DocumentKind.LEAFLET,
        title="Panadol",
        source=SourceInfo(title="Tờ hướng dẫn sử dụng", url=None),
    )


def leaflet_section() -> SectionRecord:
    return SectionRecord(
        key=LEAFLET_KEY,
        document_key="leaflet:thuoc-giam-dau:panadol",
        heading="Thông tin chi tiết",
        context_path=["Thông tin chi tiết"],
        ordinal=1,
        blocks=[
            BlockRecord(
                kind=BlockKind.PROSE, markdown="Panadol chứa paracetamol 500 mg."
            )
        ],
    )


async def seed_release(
    sessions: async_sessionmaker[AsyncSession],
    *,
    collection_key: str,
    document: DocumentRecord,
    sections: Sequence[SectionRecord],
    glossary: Sequence[GlossaryEntry] = (),
    mappings: Sequence[ColloquialMappingRecord] = (),
    publish: bool = True,
) -> SeededRelease:
    collection_id, document_id, release_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    drafts: dict[str, list[ChunkRecord]] = {}
    async with sessions.begin() as session:
        session.add(
            CollectionTable(
                id=collection_id,
                key=collection_key,
                title=collection_key,
                owner_user_id=None,
                visibility="public",
                current_release_id=None,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        await session.flush()
        session.add(
            DocumentTable(
                id=document_id,
                collection_id=collection_id,
                key=document.key,
                title=document.title,
                source_title=document.source.title,
            )
        )
        session.add(
            ReleaseTable(
                id=release_id,
                collection_id=collection_id,
                number=1,
                status="ready",
                bundle_digest="seed",
                chunker_version=CHUNKER_VERSION,
                embedding_model="fake-embedding-4d",
                stats={},
                created_at=NOW,
                ready_at=NOW,
                published_at=NOW if publish else None,
            )
        )
        await session.flush()
        chunks = chunk_document(document_id, document, sections, glossary, mappings)
        for section in sections:
            drafts[section.key] = [d for d in chunks if section.key in d.section_keys]
        session.add_all(
            ChunkVersionTable(
                id=draft.chunk_version_id,
                document_id=document_id,
                ordinal=draft.ordinal,
                section_keys=list(draft.section_keys),
                headings=list(draft.headings),
                chunk_text=draft.chunk_text,
                context_header=draft.context_header,
                embedding_text_sha256=draft.embedding_text_sha256,
                start_page=draft.start_page,
                end_page=draft.end_page,
                term_annotations=[
                    a.model_dump(mode="json") for a in draft.term_annotations
                ],
                colloquial=draft.colloquial.model_dump(mode="json")
                if draft.colloquial is not None
                else None,
                chunker_version=CHUNKER_VERSION,
                created_at=NOW,
            )
            for draft in chunks
        )
        await session.flush()
        session.add_all(
            ReleaseChunkTable(
                release_id=release_id,
                chunk_version_id=draft.chunk_version_id,
                document_id=document_id,
                ordinal=draft.ordinal,
            )
            for draft in chunks
        )
        await session.flush()
        if publish:
            await session.execute(
                update(CollectionTable)
                .where(CollectionTable.id == collection_id)
                .values(current_release_id=release_id)
            )
    return SeededRelease(
        collection_id=collection_id,
        document_id=document_id,
        release_id=release_id,
        drafts=drafts,
    )


# P6: citations must point at real chunk versions and releases (message_citations FKs).
CITED_SOURCE = "Dược thư Quốc gia Việt Nam"
CITED_TITLE = "Paracetamol"
CITED_SECTION = "Liều lượng và cách dùng"


async def seed_cited_release(
    sessions: async_sessionmaker[AsyncSession], *, publish: bool = True
) -> SeededRelease:
    """A three-chunk dosage release with a unique collection key and unique chunk texts.

    Chunk and revision ids derive from the text, so unique markers let tests that share
    the migrated database seed as often as they like.
    """
    suffix = uuid.uuid4().hex[:8]
    return await seed_release(
        sessions,
        collection_key=f"cited-{suffix}",
        document=paracetamol_document(),
        sections=[dosage_section(markers=[f"{suffix}a", f"{suffix}b", f"{suffix}c"])],
        publish=publish,
    )


def dosage_drafts(seeded: SeededRelease) -> list[ChunkRecord]:
    return seeded.drafts[DOSAGE_KEY]


async def add_release(
    sessions: async_sessionmaker[AsyncSession],
    collection_id: uuid.UUID,
    *,
    number: int,
) -> uuid.UUID:
    """A ready, unpublished release without chunks in an existing collection."""
    release_id = uuid.uuid4()
    async with sessions.begin() as session:
        session.add(
            ReleaseTable(
                id=release_id,
                collection_id=collection_id,
                number=number,
                status="ready",
                bundle_digest=f"seed-{number}",
                chunker_version=CHUNKER_VERSION,
                embedding_model="fake-embedding-4d",
                stats={},
                created_at=NOW,
                ready_at=NOW,
                published_at=None,
            )
        )
    return release_id


def citation_for(
    seeded: SeededRelease,
    *,
    index: int,
    position: int,
    release_id: uuid.UUID | None = None,
) -> Citation:
    """The exact `Citation` the repository rebuilds from the seeded rows."""
    matched = dosage_drafts(seeded)[position]
    return Citation(
        index=index,
        chunk_version_id=matched.chunk_version_id,
        release_id=release_id if release_id is not None else seeded.release_id,
        source=CITED_SOURCE,
        title=CITED_TITLE,
        section=CITED_SECTION,
        start_page=matched.start_page,
        end_page=matched.end_page,
        snippet=make_preview(matched.chunk_text, SNIPPET_CHARS),
    )


def hit_for(seeded: SeededRelease, position: int = 0, *, fusion: float = 0.9) -> Hit:
    draft = dosage_drafts(seeded)[position]
    return Hit(
        chunk_version_id=draft.chunk_version_id,
        release_id=seeded.release_id,
        collection_id=seeded.collection_id,
        document_key=paracetamol_document().key,
        ordinal=draft.ordinal,
        section_keys=list(draft.section_keys),
        headings=list(draft.headings),
        source=CITED_SOURCE,
        title=CITED_TITLE,
        start_page=draft.start_page,
        end_page=draft.end_page,
        context_header=draft.context_header,
        chunk_text=draft.chunk_text,
        embedding_text=draft.embedding_text,
        fusion_score=fusion,
        matched_queries=[],
    )


async def cite_chunk(
    database: Database, chunk_version_id: uuid.UUID, release_id: uuid.UUID
) -> None:
    """Cite the chunk version from a new assistant message of a new user's conversation.

    `message_citations` holds the chunk version and the release with ON DELETE RESTRICT,
    as an answer that quoted them does.
    """
    user_id, conversation_id, message_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    values = {
        "user": user_id,
        "email": f"{user_id.hex[:12]}@example.com",
        "conversation": conversation_id,
        "message": message_id,
        "chunk": chunk_version_id,
        "release": release_id,
        "now": NOW,
    }
    async with database.engine.begin() as connection:
        for statement in (
            'INSERT INTO "user" (id, email, hashed_password, is_active, is_superuser, '
            "is_verified) VALUES (:user, :email, 'x', true, false, true)",
            "INSERT INTO conversations (id, user_id, title, created_at, updated_at) "
            "VALUES (:conversation, :user, 't', :now, :now)",
            "INSERT INTO messages (id, conversation_id, role, content, status, "
            "created_at) VALUES (:message, :conversation, 'assistant', 'a', 'complete', "
            ":now)",
            'INSERT INTO message_citations (message_id, "index", chunk_version_id, '
            "release_id) VALUES (:message, 1, :chunk, :release)",
        ):
            await connection.execute(text(statement), values)
