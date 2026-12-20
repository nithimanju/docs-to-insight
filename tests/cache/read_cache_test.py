"""Read cache: LRU bound, generation counters, Valkey behaviour over fakeredis, factory."""

from __future__ import annotations

import fakeredis
import pytest
import redis

from src.cache import read_cache
from src.cache.read_cache import InProcessCache, ValkeyCache, build_read_cache


def test_least_recently_used_entry_is_evicted() -> None:
    cache = InProcessCache(max_entries=2)
    cache.set("a", "1")
    cache.set("b", "2")
    cache.get("a")
    cache.set("c", "3")

    assert (cache.get("a"), cache.get("b"), cache.get("c")) == ("1", None, "3")


def test_rejects_zero_size() -> None:
    with pytest.raises(ValueError):
        InProcessCache(0)


def test_in_process_generation_starts_at_zero_and_bump_increments() -> None:
    cache = InProcessCache(max_entries=2)
    assert cache.generation("list") == 0
    cache.bump("list")
    cache.bump("list")
    assert (cache.generation("list"), cache.generation("doc:1")) == (2, 0)


@pytest.fixture
def client() -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis(decode_responses=True)


def test_valkey_prefixes_keys_and_sets_ttl_on_values(client: fakeredis.FakeRedis) -> None:
    cache = ValkeyCache("redis://unused", 60, "dti:v1:", client=client)
    cache.set("k", "v")

    assert cache.get("k") == "v"
    assert client.get("dti:v1:k") == "v"
    assert 0 < client.ttl("dti:v1:k") <= 60


def test_valkey_counters_increment_and_never_expire(client: fakeredis.FakeRedis) -> None:
    cache = ValkeyCache("redis://unused", 60, "p:", client=client)
    assert cache.generation("list") == 0
    cache.bump("list")
    cache.bump("list")

    assert cache.generation("list") == 2
    assert client.ttl("p:gen:list") == -1


def test_valkey_is_built_with_short_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(
        redis.Redis, "from_url", lambda url, **kw: seen.update(kw) or fakeredis.FakeRedis()
    )
    ValkeyCache("redis://x", 1, "p:")
    assert seen["socket_timeout"] <= 1 and seen["socket_connect_timeout"] <= 1


class BrokenClient:
    def __getattr__(self, name: str):
        def fail(*args, **kwargs):
            raise redis.exceptions.ConnectionError("down")

        return fail


def test_valkey_errors_become_misses_and_never_raise() -> None:
    cache = ValkeyCache("redis://unused", 60, "p:", client=BrokenClient())  # type: ignore[arg-type]

    assert cache.get("k") is None
    assert cache.generation("list") == -1
    cache.set("k", "v")
    cache.bump("list")


def test_unknown_backend_fails_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(read_cache.settings, "CACHE_BACKEND", "memcached")
    with pytest.raises(ValueError, match="memcached"):
        build_read_cache()


def test_factory_picks_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(read_cache.settings, "CACHE_BACKEND", "memory")
    assert isinstance(build_read_cache(), InProcessCache)
    monkeypatch.setattr(read_cache.settings, "CACHE_BACKEND", "valkey")
    assert isinstance(build_read_cache(), ValkeyCache)
