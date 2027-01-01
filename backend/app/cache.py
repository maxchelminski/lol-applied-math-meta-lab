"""Thread-safe in-memory TTL cache for analytics bundles and API responses."""

from __future__ import annotations

import importlib
import json
import logging
import math
import threading
import time
from collections import OrderedDict
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

_MAX_INFLIGHT_LOCKS = 512

_GoogleAPIError: type[Exception]
_NotFound: type[Exception]
try:
    from google.api_core.exceptions import GoogleAPIError as _GoogleAPIError
    from google.api_core.exceptions import NotFound as _NotFound
except ImportError:  # pragma: no cover - optional in local duckdb-only env
    _GoogleAPIError = RuntimeError
    _NotFound = FileNotFoundError

_GCS_READ_ERRORS = (_NotFound, _GoogleAPIError, OSError, ValueError, TypeError, AttributeError, RuntimeError)
_GCS_WRITE_ERRORS = (_GoogleAPIError, OSError, ValueError, RuntimeError)


class TTLCache:
    """Bounded, thread-safe TTL cache using LRU eviction when full."""

    def __init__(self, max_size: int = 64, ttl_seconds: float = 1800.0) -> None:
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


_inflight_guard = threading.Lock()
_inflight_locks: OrderedDict[Any, threading.Lock] = OrderedDict()


def get_inflight_lock(key: Any) -> threading.Lock:
    """Return a bounded per-key Lock so concurrent cache misses only compute once."""
    with _inflight_guard:
        lock = _inflight_locks.get(key)
        if lock is not None:
            _inflight_locks.move_to_end(key)
            return lock
        while len(_inflight_locks) >= _MAX_INFLIGHT_LOCKS:
            evicted = False
            for old_key, old_lock in list(_inflight_locks.items()):
                if not old_lock.locked():
                    del _inflight_locks[old_key]
                    evicted = True
                    break
            if not evicted:
                break
        lock = threading.Lock()
        _inflight_locks[key] = lock
        return lock


_gcs_lock = threading.Lock()
_gcs_client: Any | None = None


def _get_gcs_bucket() -> Any | None:
    global _gcs_client
    cfg = get_settings()
    if cfg.storage_backend.lower() != "bigquery" or not cfg.gcs_bucket:
        return None
    with _gcs_lock:
        if _gcs_client is None:
            gcs_storage = importlib.import_module("google.cloud.storage")
            _gcs_client = gcs_storage.Client(project=cfg.gcp_project_id or None)
        client = _gcs_client
    return client.bucket(cfg.gcs_bucket)


def read_gcs_snapshot(blob_name: str) -> tuple[dict[str, Any] | None, float]:
    """Read a JSON snapshot from gs://<bucket>/cache/<blob_name>. Returns (payload, age_seconds)."""
    try:
        bucket = _get_gcs_bucket()
        if bucket is None:
            return None, math.inf
        blob = bucket.blob(f"cache/{blob_name}")
        envelope = json.loads(blob.download_as_text())
        if not isinstance(envelope, dict):
            return None, math.inf
        ts = float(envelope.get("ts", 0.0))
        data = envelope.get("data")
        if not isinstance(data, dict):
            return None, math.inf
        return data, max(0.0, time.time() - ts)
    except _NotFound:
        return None, math.inf
    except _GCS_READ_ERRORS as exc:
        logger.warning("GCS snapshot read failed for %s: %s", blob_name, exc)
        return None, math.inf


def write_gcs_snapshot_async(blob_name: str, payload: dict[str, Any]) -> None:
    """Write a JSON snapshot to GCS in a background daemon thread."""
    if get_settings().storage_backend.lower() != "bigquery" or not get_settings().gcs_bucket:
        return

    def _upload() -> None:
        try:
            bucket = _get_gcs_bucket()
            if bucket is None:
                return
            blob = bucket.blob(f"cache/{blob_name}")
            blob.upload_from_string(
                json.dumps({"ts": time.time(), "data": payload}),
                content_type="application/json",
            )
        except _GCS_WRITE_ERRORS as exc:
            logger.warning("GCS snapshot write failed for %s: %s", blob_name, exc)

    threading.Thread(target=_upload, daemon=True).start()


pair_bundle_cache = TTLCache(max_size=64, ttl_seconds=1800.0)
meta_cache = TTLCache(max_size=64, ttl_seconds=1800.0)
spectral_cache = TTLCache(max_size=64, ttl_seconds=1800.0)
metadata_cache = TTLCache(max_size=4, ttl_seconds=900.0)
champion_detail_cache = TTLCache(max_size=128, ttl_seconds=1800.0)
champion_items_cache = TTLCache(max_size=128, ttl_seconds=1800.0)
matchup_detail_cache = TTLCache(max_size=128, ttl_seconds=1800.0)


def clear_caches() -> None:
    """Clear all module-level analytics caches."""
    pair_bundle_cache.clear()
    meta_cache.clear()
    spectral_cache.clear()
    metadata_cache.clear()
    champion_detail_cache.clear()
    champion_items_cache.clear()
    matchup_detail_cache.clear()
