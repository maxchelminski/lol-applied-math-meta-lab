"""Thread-safe in-memory TTL cache for analytics bundles and API responses."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any


class TTLCache:
    """Bounded, thread-safe TTL cache using LRU eviction when full."""

    def __init__(self, max_size: int = 64, ttl_seconds: float = 600.0) -> None:
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._store: OrderedDict[Any, tuple[float, Any]] = OrderedDict()

    def get(self, key: Any) -> Any | None:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if now >= expires_at:
                del self._store[key]
                return None
            self._store.move_to_end(key)
            return value

    def set(self, key: Any, value: Any) -> None:
        expires_at = time.monotonic() + self.ttl_seconds
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (expires_at, value)
            while len(self._store) > self.max_size:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)


pair_bundle_cache = TTLCache(max_size=64, ttl_seconds=600.0)
meta_cache = TTLCache(max_size=64, ttl_seconds=600.0)
spectral_cache = TTLCache(max_size=64, ttl_seconds=600.0)
metadata_cache = TTLCache(max_size=4, ttl_seconds=300.0)
champion_detail_cache = TTLCache(max_size=128, ttl_seconds=600.0)
champion_items_cache = TTLCache(max_size=128, ttl_seconds=600.0)


def clear_caches() -> None:
    """Clear all module-level analytics caches."""
    pair_bundle_cache.clear()
    meta_cache.clear()
    spectral_cache.clear()
    metadata_cache.clear()
    champion_detail_cache.clear()
    champion_items_cache.clear()
