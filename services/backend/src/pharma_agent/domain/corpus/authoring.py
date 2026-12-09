"""Turn authored Markdown documents into a KnowledgeBundle (spec §5.2).

The backend chunker splits the documents into chunks here, and the in-memory v2 bundle feeds
the same import as the CLI. Document keys are prefixed with the collection key: chunk ids
derive from section keys, and two collections must never share a point in Qdrant.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from pharma_agent.domain.corpus.bundle import (
    BUNDLE_SCHEMA_VERSION,
    BlockKind,
    BlockRecord,
    BundleCollection,
    BundleGenerator,
    BundleManifest,
    ChunkRecord,
    ColloquialMappingRecord,
    DocumentRecord,
    GlossaryEntry,
    KnowledgeBundle,
    SectionRecord,
    SourceInfo,
)
from pharma_agent.domain.corpus.chunking import CHUNKER_VERSION, chunk_document
from pharma_agent.domain.corpus.models import (
    Collection,
    collection_id_for,
    document_id_for,
)
from pharma_agent.domain.corpus.source import SourceDocument

AUTHORING_GENERATOR = BundleGenerator(
    name="vipharmind-authoring", version="1", build_id=""
)
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(text: str, *, max_length: int = 80) -> str:
    """ASCII, lower case, words joined by hyphens; Vietnamese marks are dropped."""
    folded = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    plain = "".join(c for c in folded if unicodedata.category(c) != "Mn").lower()
    return _NON_SLUG.sub("-", plain).strip("-")[:max_length].strip("-")


def document_key(collection: Collection, document: SourceDocument) -> str:
    """Bundle key of an authored document: ``<collection key>:<document key>``."""
    return f"{collection.key}:{document.key}"


def section_key(document_key: str, path: Sequence[str]) -> str:
    """Bundle key of the section at heading `path`; an empty path gives ``#body``."""
    if not path:
        return f"{document_key}#body"
    return f"{document_key}#{'/'.join(slugify(part) for part in path)}"


@dataclass(frozen=True)
class MarkdownSection:
    """A section split from authored markdown: heading, path, ordinal and blocks."""

    heading: str
    path: tuple[str, ...]
    ordinal: int
    blocks: list[BlockRecord]


def _blocks(lines: Sequence[str], next_table: list[int]) -> list[BlockRecord]:
    """Runs of table rows become table blocks; everything between them is prose."""
    blocks: list[BlockRecord] = []
    prose: list[str] = []
    table: list[str] = []
    in_fence = False

    def flush_prose() -> None:
        text = "\n".join(prose).strip()
        if text:
            blocks.append(BlockRecord(kind=BlockKind.PROSE, markdown=text))
        prose.clear()

    def flush_table() -> None:
        if table:
            next_table[0] += 1
            blocks.append(
                BlockRecord(
                    kind=BlockKind.TABLE,
                    markdown="\n".join(table).strip(),
                    table_key=f"t{next_table[0]}",
                )
            )
        table.clear()

    for line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.strip().startswith("|"):
            flush_prose()
            table.append(line.strip())
            continue
        flush_table()
        prose.append(line)
    flush_table()
    flush_prose()
    return blocks


def split_markdown(markdown: str, *, fallback_heading: str) -> list[MarkdownSection]:
    """Split on headings outside fenced code.

    Text before the first heading, or a document without headings, is a section titled
    `fallback_heading`. Sections without any content are dropped.
    """
    parts: list[tuple[str, tuple[str, ...], list[str]]] = [(fallback_heading, (), [])]
    stack: list[tuple[int, str]] = []
    in_fence = False
    for line in markdown.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match is None:
            parts[-1][2].append(line)
            continue
        level, heading = len(match.group(1)), match.group(2).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, heading))
        parts.append((heading, tuple(title for _, title in stack), []))
    sections: list[MarkdownSection] = []
    tables = [0]
    for heading, path, lines in parts:
        blocks = _blocks(lines, tables)
        if blocks:
            sections.append(MarkdownSection(heading, path, len(sections) + 1, blocks))
    return sections


def section_choices(
    collection: Collection, documents: Sequence[SourceDocument]
) -> list[tuple[str, str]]:
    """(section key, "Document › Heading") for every section, in reading order."""
    choices: list[tuple[str, str]] = []
    for document in documents:
        key = document_key(collection, document)
        for section in split_markdown(
            document.markdown, fallback_heading=document.title
        ):
            label = " › ".join([document.title, *section.path])
            choices.append((section_key(key, section.path), label))
    return choices


def chunk_sections(
    collection_key: str,
    documents: Sequence[DocumentRecord],
    sections: Sequence[SectionRecord],
    glossary: Sequence[GlossaryEntry],
    mappings: Sequence[ColloquialMappingRecord],
) -> list[ChunkRecord]:
    """The chunks of `documents`, in document order, made by the backend chunker.

    Sections of a document not in `documents` are ignored.
    """
    collection_id = collection_id_for(collection_key)
    by_document: dict[str, list[SectionRecord]] = {}
    for section in sections:
        by_document.setdefault(section.document_key, []).append(section)
    return [
        chunk
        for document in documents
        for chunk in chunk_document(
            document_id_for(collection_id, document.key),
            document,
            by_document.get(document.key, []),
            glossary,
            mappings,
        )
    ]


def build_bundle(
    collection: Collection,
    documents: Sequence[SourceDocument],
    glossary: Sequence[GlossaryEntry],
    colloquial: Sequence[ColloquialMappingRecord],
) -> KnowledgeBundle:
    """Build the knowledge bundle of a collection's authored content.

    Deterministic: the same content gives the same bundle digest, so republishing
    unchanged content is a no-op.
    """
    document_records: list[DocumentRecord] = []
    section_records: list[SectionRecord] = []
    for document in sorted(documents, key=lambda d: d.key):
        key = document_key(collection, document)
        document_records.append(
            DocumentRecord(
                key=key,
                kind=document.kind,
                title=document.title,
                source=SourceInfo(
                    title=document.source_title or document.title,
                    url=document.source_url,
                ),
            )
        )
        section_records.extend(
            SectionRecord(
                key=section_key(key, section.path),
                document_key=key,
                heading=section.heading,
                context_path=list(section.path),
                ordinal=section.ordinal,
                blocks=section.blocks,
            )
            for section in split_markdown(
                document.markdown, fallback_heading=document.title
            )
        )
    known = {section.key for section in section_records}
    mappings = [
        mapping.model_copy(
            update={"section_keys": [k for k in mapping.section_keys if k in known]}
        )
        for mapping in colloquial
    ]
    chunks = chunk_sections(
        collection.key, document_records, section_records, glossary, mappings
    )
    return KnowledgeBundle(
        manifest=BundleManifest(
            schema_version=BUNDLE_SCHEMA_VERSION,
            collection=BundleCollection(key=collection.key, title=collection.title),
            generator=AUTHORING_GENERATOR,
            source_digests={},
            document_count=len(document_records),
            chunk_count=len(chunks),
            chunker_version=CHUNKER_VERSION,
            files={},
        ),
        documents=document_records,
        chunks=chunks,
        glossary=list(glossary),
        colloquial_mappings=mappings,
    )
