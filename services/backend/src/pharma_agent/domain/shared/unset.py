"""A marker for a field a change leaves out, as opposed to None, which clears it."""

from enum import Enum, auto


class Unset(Enum):
    """The type of UNSET."""

    UNSET = auto()


UNSET = Unset.UNSET
type QuotaChange = int | Unset | None
