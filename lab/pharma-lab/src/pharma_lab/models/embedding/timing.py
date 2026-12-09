"""How long embedding a text takes, estimated from a runtime profile's measurements."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

DEFAULT_SECONDS_PER_CHARACTER = 0.0002
# Every text also costs a request slot, whatever its length.
SECONDS_PER_TEXT = 0.01


def seconds_per_character(
    selected: Mapping[str, object], measurements: Sequence[Mapping[str, object]]
) -> float:
    """Seconds one input character takes at the profile's chosen runtime level."""
    for measurement in measurements:
        characters = measurement.get("input_characters")
        elapsed = measurement.get("elapsed_seconds")
        if (
            measurement.get("status") == "ok"
            and measurement.get("candidate") == selected
            and isinstance(characters, int)
            and isinstance(elapsed, float)
            and characters > 0
        ):
            return elapsed / characters
    return DEFAULT_SECONDS_PER_CHARACTER
