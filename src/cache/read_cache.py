"""Cache for the document read APIs, behind an interface so the store can be swapped.

Values are JSON strings. Clearing works by bumping generation counters that are part of the
keys (see decisions.md, DOC-17).
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Protocol

import redis

from src.config import settings
from src.utils.logger import logger

UNAVAILABLE = -1


class ReadCache(Protocol):
    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str) -> None: ...

    def generation(self, name: str) -> int:
        """Current counter (0 if absent), or -1 when the cache is unavailable: skip it."""
        ...

    def bump(self, name: str) -> None: ...


class InProcessCache:
    """Thread-safe LRU cache held in this process's memory."""

    def __init__(self, max_entries: int) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._max_entries = max_entries
        self._entries: OrderedDict[str, str] = OrderedDict()
        self._generations: dict[str, int] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            if key not in self._entries:
                return None
            self._entries.move_to_end(key)
            return self._entries[key]

    def set(self, key: str, value: str) -> None:
        with self._lock:
            self._entries[key] = value
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def generation(self, name: str) -> int:
        with self._lock:
            return self._generations.get(name, 0)

    def bump(self, name: str) -> None:
        with self._lock:
            self._generations[name] = self._generations.get(name, 0) + 1


class ValkeyCache:
    """Valkey/Redis-backed cache shared by every process; never raises to callers."""

    def __init__(
        self,
        url: str,
        ttl_seconds: int,
        key_prefix: str,
        client: redis.Redis | None = None,
    ) -> None:
        self._client = client or redis.Redis.from_url(
            url, socket_timeout=0.5, socket_connect_timeout=0.5, decode_responses=True
        )
        self._ttl = ttl_seconds
        self._prefix = key_prefix

    def get(self, key: str) -> str | None:
        try:
            return self._client.get(f"{self._prefix}{key}")
        except redis.exceptions.RedisError:
            logger.exception("read cache unavailable on get; serving from the database")
            return None

    def set(self, key: str, value: str) -> None:
        try:
            self._client.set(f"{self._prefix}{key}", value, ex=self._ttl)
        except redis.exceptions.RedisError:
            logger.exception("read cache unavailable on set; value not cached")

    def generation(self, name: str) -> int:
        try:
            value = self._client.get(f"{self._prefix}gen:{name}")
            return int(value) if value is not None else 0
        except redis.exceptions.RedisError:
            logger.exception("read cache unavailable on generation; skipping the cache")
            return UNAVAILABLE

    def bump(self, name: str) -> None:
        try:
            self._client.incr(f"{self._prefix}gen:{name}")  # no TTL, on purpose
        except redis.exceptions.RedisError:
            logger.exception("cache clear missed for %s; stale entries last until TTL", name)


def build_read_cache() -> ReadCache:
    backend = settings.CACHE_BACKEND
    if backend == "memory":
        return InProcessCache(settings.READ_CACHE_MAX_ENTRIES)
    if backend == "valkey":
        return ValkeyCache(
            settings.CACHE_URL,
            settings.CACHE_TTL_SECONDS,
            f"dti:v{settings.PARSED_CONTENT_VERSION}:",
        )
    raise ValueError(f"CACHE_BACKEND must be 'memory' or 'valkey', got {backend!r}")
