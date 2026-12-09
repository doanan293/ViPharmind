"""The corpus chunker, chunk identities and glossary enrichment of the knowledge bundle.

Copied from the backend corpus domain (``chunking``, ``enrichment``, ``identity`` and the
id functions of ``models``): the lab and the backend must give the same chunk ids for the
same bundle, which ``tests/bundle/test_chunker_ids.py`` checks against frozen ids.
"""

import hashlib
import json
import re
import unicodedata
import uuid
from collections.abc import Iterable, Mapping, Sequence
from functools import cache

from pydantic import BaseModel, ConfigDict

from pharma_lab.bundle.contract import (
    MAX_CHUNK_CHARS,
    TARGET_CHUNK_CHARS,
    BlockKind,
    ColloquialMapping,
    ColloquialMappingRecord,
    DocumentRecord,
    GlossaryEntry,
    SectionRecord,
    TermAnnotation,
)


def normalize_text(text: str) -> str:
    """NFC, unify line endings, drop trailing spaces per line and outer blank lines."""
    unified = (
        unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    )
    lines = [line.rstrip() for line in unified.split("\n")]
    start = 0
    end = len(lines)
    while start < end and not lines[start]:
        start += 1
    while end > start and not lines[end - 1]:
        end -= 1
    return "\n".join(lines[start:end])


CORPUS_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "pharma-agent:corpus:v1")
_SEPARATOR = "\x1f"


def _normalized(value: object) -> object:
    if isinstance(value, str):
        return normalize_text(value)
    if isinstance(value, Mapping):
        return {str(key): _normalized(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalized(item) for item in value]
    return value


def canonical_json(value: object) -> str:
    """Sorted keys, no insignificant whitespace, every string normalized."""
    return json.dumps(
        _normalized(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def sha256_hex(text: str) -> str:
    """Hex sha256 of `text` encoded as UTF-8."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk_version_id(
    document_id: uuid.UUID,
    section_keys: Sequence[str],
    chunk_text: str,
    embedding_text: str,
    chunker_version: str,
) -> uuid.UUID:
    """Stable id of a chunk version, a uuid5 of its document, sections and texts.

    Scoped to one document of one collection, and to the sections the chunk holds, so
    the same leaflet in two collections, or repeated text in one leaflet, never shares a
    row.
    """
    digest = sha256_hex(
        _SEPARATOR.join(
            (
                str(document_id),
                ",".join(section_keys),
                normalize_text(chunk_text),
                normalize_text(embedding_text),
                chunker_version,
            )
        )
    )
    return uuid.uuid5(CORPUS_NAMESPACE, "chunk" + _SEPARATOR + digest)


def collection_id_for(key: str) -> uuid.UUID:
    """Stable id of the collection with `key`."""
    return uuid.uuid5(CORPUS_NAMESPACE, f"collection\x1f{key}")


def document_id_for(collection_id: uuid.UUID, key: str) -> uuid.UUID:
    """Stable id of the document with `key` in a collection."""
    return uuid.uuid5(CORPUS_NAMESPACE, f"document\x1f{collection_id}\x1f{key}")


TERM_ANNOTATION_LIMIT = 8
COLLOQUIAL_ALIAS_LABEL = "Tên gọi khác"
VISUAL_SIGN_LABEL = "Dấu hiệu nhận biết"
TERM_SEARCH_PREFIX = "Thuật ngữ: "
_WORD_CHARS = "A-Za-zÀ-ỹ0-9"
_WHITESPACE_RE = re.compile(r"\s+")


def _normalized_list(values: Iterable[str]) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()
    for raw in values:
        text = _WHITESPACE_RE.sub(" ", raw).strip()
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        output.append(text)
    return output


def build_context_header(title: str, context_path: Sequence[str]) -> str:
    r"""``title\n> path...`` without blank lines or colloquial label lines."""
    raw = "\n> ".join(line for line in (title, *context_path) if line)
    labels = (
        f"{COLLOQUIAL_ALIAS_LABEL}:".casefold(),
        f"{VISUAL_SIGN_LABEL}:".casefold(),
    )
    lines = [
        line.strip()
        for line in raw.splitlines()
        if line.strip() and not line.strip().casefold().startswith(labels)
    ]
    return "\n".join(lines).strip()


@cache
def _term_pattern(match_text: str, *, case_sensitive: bool) -> re.Pattern[str]:
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(
        rf"(?<![{_WORD_CHARS}]){re.escape(match_text)}(?![{_WORD_CHARS}])", flags
    )


def detect_terms(text: str, glossary: Sequence[GlossaryEntry]) -> list[TermAnnotation]:
    """Glossary terms found in ``text``, by first occurrence, at most 8 matches."""
    matches: list[tuple[int, str, GlossaryEntry]] = []
    seen_terms: set[str] = set()
    for entry in glossary:
        term = entry.term.strip()
        best: re.Match[str] | None = None
        for match_text in _normalized_list([term, *entry.aliases]):
            match = _term_pattern(
                match_text, case_sensitive=entry.case_sensitive
            ).search(text)
            if match is not None and (best is None or match.start() < best.start()):
                best = match
        if best is None or term in seen_terms:
            continue
        seen_terms.add(term)
        matches.append((best.start(), term, entry))
    matches.sort(key=lambda item: (item[0], item[1]))

    annotations: list[TermAnnotation] = []
    seen_annotations: set[str] = set()
    for _, term, entry in matches[:TERM_ANNOTATION_LIMIT]:
        if not term or term.casefold() in seen_annotations:
            continue
        seen_annotations.add(term.casefold())
        vi = _normalized_list(entry.vietnamese_expansions)
        en = _normalized_list(entry.english_expansions)
        if vi or en:
            annotations.append(TermAnnotation(term=term, vi=vi, en=en))
    return annotations


def mapping_for_section(
    section_key: str, mappings: Sequence[ColloquialMappingRecord]
) -> ColloquialMapping | None:
    """Colloquial names of the first record that maps `section_key`.

    None when no record maps it or the mapping is empty after normalisation.
    """
    for record in mappings:
        if section_key not in record.section_keys:
            continue
        mapping = ColloquialMapping(
            key=record.key.strip(),
            aliases=_normalized_list(record.aliases),
            visual_sign=record.visual_sign.strip(),
            product_names=_normalized_list(record.product_names),
        )
        has_content = (
            mapping.key
            or mapping.aliases
            or mapping.visual_sign
            or mapping.product_names
        )
        return mapping if has_content else None
    return None


def _colloquial_text(mapping: ColloquialMapping, visible_text: str) -> str:
    visible = visible_text.casefold()
    lines: list[str] = []
    aliases = [
        alias
        for alias in _normalized_list(mapping.aliases)
        if alias.casefold() not in visible
    ]
    if aliases:
        lines.append(f"{COLLOQUIAL_ALIAS_LABEL}: {', '.join(aliases)}")
    visual_sign = mapping.visual_sign.strip()
    if visual_sign and visual_sign.casefold() not in visible:
        lines.append(f"{VISUAL_SIGN_LABEL}: {visual_sign}")
    return "\n".join(lines)


def _term_search_text(terms: Sequence[TermAnnotation]) -> str:
    parts: list[str] = []
    seen: set[str] = set()
    for annotation in terms:
        term = annotation.term.strip()
        if not term or term in seen:
            continue
        seen.add(term)
        expansion = "; ".join(_normalized_list([*annotation.vi, *annotation.en]))
        if expansion:
            parts.append(f"{term} = {expansion}")
        if len(seen) >= TERM_ANNOTATION_LIMIT:
            break
    return TERM_SEARCH_PREFIX + " | ".join(parts) if parts else ""


def compose_embedding_text(
    *,
    context_header: str,
    chunk_text: str,
    colloquial: ColloquialMapping | None,
    terms: Sequence[TermAnnotation],
) -> str:
    """Header, unseen colloquial names, chunk, then term expansions."""
    visible_text = f"{context_header}\n\n{chunk_text}" if context_header else chunk_text
    parts: list[str] = []
    if context_header:
        parts.append(context_header)
    if colloquial is not None:
        colloquial_text = _colloquial_text(colloquial, visible_text)
        if colloquial_text:
            parts.append(colloquial_text)
    parts.append(chunk_text)
    term_text = _term_search_text(terms)
    if term_text and "thuật ngữ:" not in "\n\n".join(parts).casefold():
        parts.append(term_text)
    return "\n\n".join(parts).strip()


CHUNKER_VERSION = "chunker-v2"
# The default chunking, TARGET_CHUNK_CHARS and MAX_CHUNK_CHARS, lives with the bundle
# manifest that may override it.

_PARAGRAPH_BREAK_RE = re.compile(r"\n\s*\n")
_SENTENCE_END_RE = re.compile(r"[.!?;:…]\s+")
_LAST_WORD_RE = re.compile(r"\s+\S*$")
# Leaflet tables often spread their header over several rows: the first two count.
_TABLE_HEADER_ROWS = 2


class ChunkDraft(BaseModel):
    """One chunk of a document: whole consecutive sections, or one part of a long section."""

    model_config = ConfigDict(frozen=True)

    chunk_version_id: uuid.UUID
    document_key: str
    ordinal: int
    section_keys: list[str]
    headings: list[str]
    chunk_text: str
    context_header: str
    embedding_text: str
    embedding_text_sha256: str
    start_page: int | None
    end_page: int | None
    term_annotations: list[TermAnnotation]
    colloquial: ColloquialMapping | None


def split_oversized_paragraph(paragraph: str, max_chars: int) -> list[str]:
    """Cut at the last sentence end, else newline, else whitespace, else hard."""
    parts: list[str] = []
    remaining = paragraph.strip()
    while len(remaining) > max_chars:
        window = remaining[: max_chars + 1]
        split_at = -1
        sentence_ends = list(_SENTENCE_END_RE.finditer(window))
        if sentence_ends:
            split_at = sentence_ends[-1].end()
        if split_at <= 0:
            newline_at = window.rfind("\n", 0, max_chars + 1)
            if newline_at > 0:
                split_at = newline_at + 1
        if split_at <= 0:
            last_word = _LAST_WORD_RE.search(window)
            if last_word and last_word.start() > 0:
                split_at = last_word.start()
        if split_at <= 0:
            split_at = max_chars
        chunk = remaining[:split_at].strip()
        if chunk:
            parts.append(chunk)
        remaining = remaining[split_at:].strip()
    if remaining:
        parts.append(remaining)
    return parts


def split_long_text(text: str, max_chars: int) -> list[str]:
    """Pack blank-line separated paragraphs; text that fits is returned as is."""
    if len(text) <= max_chars:
        return [text]
    paragraphs = [
        paragraph.strip()
        for paragraph in _PARAGRAPH_BREAK_RE.split(text)
        if paragraph.strip()
    ]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        candidate = paragraph if not current else f"{current}\n\n{paragraph}"
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(paragraph) <= max_chars:
            current = paragraph
            continue
        chunks.extend(split_oversized_paragraph(paragraph, max_chars))
    if current:
        chunks.append(current)
    return chunks


def split_table_markdown(markdown: str, max_chars: int) -> list[str]:
    """Split rows into parts that each repeat the table's first two rows.

    The first two rows are the header whether or not the second one is a separator, because
    leaflet tables often spread their header over several rows. A part is closed before it
    reaches ``max_chars``. Text without two leading table rows is split as prose.
    """
    text = markdown.strip()
    if len(text) <= max_chars:
        return [text]
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    head = lines[:_TABLE_HEADER_ROWS]
    if len(lines) <= _TABLE_HEADER_ROWS or not all(
        line.startswith("|") for line in head
    ):
        return split_long_text(text, max_chars)
    header = "\n".join(head)
    chunks: list[str] = []
    rows: list[str] = []
    length = len(header)
    for row in lines[_TABLE_HEADER_ROWS:]:
        if rows and length + 1 + len(row) >= max_chars:
            chunks.append("\n".join([header, *rows]))
            rows = []
            length = len(header)
        rows.append(row)
        length += 1 + len(row)
    if rows:
        chunks.append("\n".join([header, *rows]))
    return chunks


def split_lines_without_breaking_entries(text: str, max_chars: int) -> list[str]:
    """Pack lines; a line starting lowercase continues the entry above it."""
    lines = [line.rstrip() for line in text.strip().splitlines() if line.strip()]
    chunks: list[str] = []
    current: list[str] = []
    for line in lines:
        candidate = "\n".join([*current, line]) if current else line
        if current and len(candidate) > max_chars:
            next_lines = [line]
            while current and next_lines[0][:1].islower():
                next_lines.insert(0, current.pop())
            if current:
                chunks.append("\n".join(current))
            current = next_lines
            continue
        current.append(line)
    if current:
        chunks.append("\n".join(current))
    return chunks


def _split_block(kind: BlockKind, text: str, max_chars: int) -> list[str]:
    if kind is BlockKind.TABLE:
        return split_table_markdown(text, max_chars)
    if kind is BlockKind.LIST or kind is BlockKind.INDEX_ENTRIES:
        return split_lines_without_breaking_entries(text, max_chars)
    return split_long_text(text, max_chars)


def section_text(section: SectionRecord) -> str:
    """The section as the model reads it: its heading, then its blocks; empty when blank."""
    body = "\n\n".join(b.markdown.strip() for b in section.blocks if b.markdown.strip())
    if not body:
        return ""
    heading = section.heading.strip()
    return f"## {heading}\n\n{body}" if heading else body


def _context_header(title: str, headings: Sequence[str]) -> str:
    names = [h.strip() for h in headings if h.strip()]
    title_text = title.strip()
    if title_text and names:
        return f"{title_text} > {'; '.join(names)}"
    return title_text or "; ".join(names)


def _pages(sections: Sequence[SectionRecord]) -> tuple[int | None, int | None]:
    starts = [s.start_page for s in sections if s.start_page is not None]
    ends = [s.end_page for s in sections if s.end_page is not None]
    return (min(starts) if starts else None, max(ends) if ends else None)


def _section_parts(section: SectionRecord, max_chars: int) -> list[str]:
    """A long section as several texts, each under max_chars and each led by the heading.

    Blocks too long on their own are split first; the pieces are then packed in order, so a
    lead-in sentence stays with the table it introduces and no part is a lone fragment.
    """
    heading = f"## {section.heading.strip()}\n\n" if section.heading.strip() else ""
    budget = max_chars - len(heading)
    pieces: list[str] = []
    for block in section.blocks:
        raw = block.markdown.strip()
        if raw:
            pieces.extend(_split_block(block.kind, raw, budget))
    parts: list[str] = []
    current = ""
    for piece in pieces:
        candidate = f"{current}\n\n{piece}" if current else piece
        if current and len(candidate) > budget:
            parts.append(current)
            candidate = piece
        current = candidate
    if current:
        parts.append(current)
    return [heading + part for part in parts]


def chunk_document(
    document_id: uuid.UUID,
    document: DocumentRecord,
    sections: Sequence[SectionRecord],
    glossary: Sequence[GlossaryEntry],
    mappings: Sequence[ColloquialMappingRecord],
    *,
    target_chars: int = TARGET_CHUNK_CHARS,
    max_chars: int = MAX_CHUNK_CHARS,
    enrichment: bool = True,
) -> list[ChunkDraft]:
    """Pack a document's sections, in order, into chunks of about target_chars.

    With `enrichment` off the indexed text is the chunk text alone, without the
    context header, colloquial names or term expansions (the enrichment ablation,
    spec v2 §2.6); the context header still labels the evidence.
    """
    groups: list[tuple[list[SectionRecord], str]] = []
    current: list[SectionRecord] = []
    current_text = ""

    def flush() -> None:
        nonlocal current, current_text
        if current:
            groups.append((current, current_text))
        current = []
        current_text = ""

    for section in sorted(sections, key=lambda s: s.ordinal):
        text = section_text(section)
        if not text:
            continue
        if len(text) > max_chars:
            flush()
            groups.extend(
                ([section], part) for part in _section_parts(section, max_chars)
            )
            continue
        if current and len(current_text) + 2 + len(text) > target_chars:
            flush()
        current_text = f"{current_text}\n\n{text}" if current_text else text
        current.append(section)
    flush()

    drafts: list[ChunkDraft] = []
    for ordinal, (members, chunk_text) in enumerate(groups, start=1):
        headings = [member.heading for member in members]
        context_header = _context_header(document.title, headings)
        colloquial = next(
            (
                mapping
                for mapping in (mapping_for_section(m.key, mappings) for m in members)
                if mapping is not None
            ),
            None,
        )
        searchable = (
            f"{context_header}\n\n{chunk_text}" if context_header else chunk_text
        )
        terms: list[TermAnnotation] = detect_terms(searchable, glossary)
        if enrichment:
            embedding_text = compose_embedding_text(
                context_header=context_header,
                chunk_text=chunk_text,
                colloquial=colloquial,
                terms=terms,
            )
        else:
            colloquial = None
            terms = []
            embedding_text = chunk_text
        start_page, end_page = _pages(members)
        drafts.append(
            ChunkDraft(
                chunk_version_id=chunk_version_id(
                    document_id,
                    [member.key for member in members],
                    chunk_text,
                    embedding_text,
                    CHUNKER_VERSION,
                ),
                document_key=document.key,
                ordinal=ordinal,
                section_keys=[member.key for member in members],
                headings=headings,
                chunk_text=chunk_text,
                context_header=context_header,
                embedding_text=embedding_text,
                embedding_text_sha256=sha256_hex(embedding_text),
                start_page=start_page,
                end_page=end_page,
                term_annotations=terms,
                colloquial=colloquial,
            )
        )
    return drafts
