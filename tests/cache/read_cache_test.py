"""In-process read cache: LRU bound and prefix clearing."""

from __future__ import annotations

import pytest

from src.cache.read_cache import InProcessCache


def test_least_recently_used_entry_is_evicted() -> None:
    cache = InProcessCache(max_entries=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.get("a")
    cache.set("c", 3)

    assert (cache.get("a"), cache.get("b"), cache.get("c")) == (1, None, 3)


def test_delete_prefix_removes_only_matching_keys() -> None:
    cache = InProcessCache(max_entries=10)
    for key in ("list:x", "list:y", "doc:1:meta", "doc:12:meta"):
        cache.set(key, key)

    cache.delete_prefix("list:")
    cache.delete_prefix("doc:1:")

    assert [cache.get(k) for k in ("list:x", "doc:1:meta", "doc:12:meta")] == [
        None,
        None,
        "doc:12:meta",
    ]


def test_rejects_zero_size() -> None:
    with pytest.raises(ValueError):
        InProcessCache(0)
