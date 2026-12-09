"""Text helpers copied from the backend's `domain/shared/text.py`."""

import re

ELLIPSIS = "…"
_WHITESPACE_RE = re.compile(r"\s+")


def _is_table_rule(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("|") and "-" in stripped and not stripped.strip("|-: ")


def make_snippet(text: str, max_chars: int) -> str:
    """One-line preview: no table pipes or rules, cut at a word boundary with "…"."""
    if max_chars < 1:
        raise ValueError("max_chars must be at least 1")
    kept = [line for line in text.splitlines() if not _is_table_rule(line)]
    flat = _WHITESPACE_RE.sub(" ", " ".join(kept).replace("|", " ")).strip()
    if len(flat) <= max_chars:
        return flat
    head = flat[: max_chars - 1]
    if flat[max_chars - 1] != " ":
        boundary = head.rfind(" ")
        if boundary > 0:
            head = head[:boundary]
    return head.rstrip() + ELLIPSIS
