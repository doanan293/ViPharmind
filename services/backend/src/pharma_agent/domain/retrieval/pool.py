"""The candidate pool of a search round: which chunks go on to the reranker."""

from collections.abc import Hashable, Sequence


def round_robin[K: Hashable](per_query: Sequence[Sequence[K]], limit: int) -> list[K]:
    """Up to `limit` distinct keys, taken round-robin by rank across the queries.

    Round-robin keeps every query's best hits in the pool when several queries run at
    once. Keys come out in the order they were picked.
    """
    selected: dict[K, None] = {}
    depth = max((len(keys) for keys in per_query), default=0)
    for rank in range(depth):
        for keys in per_query:
            if len(selected) >= limit:
                return list(selected)
            if rank < len(keys):
                selected.setdefault(keys[rank], None)
    return list(selected)
