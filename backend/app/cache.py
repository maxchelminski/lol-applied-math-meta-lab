"""Thread-safe in-memory TTL cache with single-flight computation and GCS SWR snapshots."""

from __future__ import annotations

import importlib
import json
import logging
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypedDict

from app.config import get_settings

if TYPE_CHECKING:
    import pandas as pd


class PairBundle(TypedDict):
    parts_summary: pd.DataFrame
    total_matches: int
    pair_all: pd.DataFrame
    scaling_summary: pd.DataFrame
    mastery_summary: pd.DataFrame
    synergy_df: pd.DataFrame
    counters_all: pd.DataFrame
    role_spread_matrix: dict[tuple[str, str], float]
    blind_details: dict[int, dict[str, Any]]
    team_fit_details: dict[int, dict[str, Any]]
    topo: dict[str, Any]

logger = logging.getLogger(__name__)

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


class TTLCache[T]:
    """Bounded, thread-safe TTL cache with LRU eviction and per-key single-flight computation."""

    def __init__(self, max_size: int = 64, ttl_seconds: float = 1800.0) -> None:
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._store: OrderedDict[Any, tuple[float, T]] = OrderedDict()
        self._inflight: dict[Any, threading.Lock] = {}

    def get(self, key: Any) -> T | None:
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

    def set(self, key: Any, value: T) -> None:
        expires_at = time.monotonic() + self.ttl_seconds
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (expires_at, value)
            while len(self._store) > self.max_size:
                self._store.popitem(last=False)

    def get_or_compute(self, key: Any, compute: Callable[[], T]) -> T:
        """Return cached value or compute once per key under a per-key lock."""
        cached = self.get(key)
        if cached is not None:
            return cached
        with self._lock:
            key_lock = self._inflight.setdefault(key, threading.Lock())
        with key_lock:
            cached = self.get(key)
            if cached is not None:
                return cached
            value = compute()
            self.set(key, value)
            return value

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._inflight.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)


_gcs_lock = threading.Lock()
_gcs_client: Any | None = None
_swr_guard = threading.Lock()
_swr_refreshing: set[str] = set()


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


GCS_SNAPSHOT_VERSION = 2


def read_gcs_snapshot(blob_name: str) -> tuple[dict[str, Any] | None, float]:
    """Read a versioned JSON snapshot from gs://<bucket>/cache/<blob_name>. Returns (payload, age_seconds)."""
    try:
        bucket = _get_gcs_bucket()
        if bucket is None:
            return None, math.inf
        envelope = json.loads(bucket.blob(f"cache/{blob_name}").download_as_text())
        if (
            not isinstance(envelope, dict)
            or envelope.get("v") != GCS_SNAPSHOT_VERSION
            or not isinstance(envelope.get("data"), dict)
        ):
            return None, math.inf
        return envelope["data"], max(0.0, time.time() - float(envelope.get("ts", 0.0)))
    except _NotFound:
        return None, math.inf
    except _GCS_READ_ERRORS as exc:
        logger.warning("GCS snapshot read failed for %s: %s", blob_name, exc)
        return None, math.inf


def _write_gcs_snapshot(blob_name: str, payload: dict[str, Any]) -> None:
    try:
        bucket = _get_gcs_bucket()
        if bucket is None:
            return
        bucket.blob(f"cache/{blob_name}").upload_from_string(
            json.dumps({"v": GCS_SNAPSHOT_VERSION, "ts": time.time(), "data": payload}),
            content_type="application/json",
        )
    except _GCS_WRITE_ERRORS as exc:
        logger.warning("GCS snapshot write failed for %s: %s", blob_name, exc)


def get_with_gcs_swr(
    cache: TTLCache[dict[str, Any]],
    key: Any,
    blob_name: str,
    stale_after_sec: float,
    compute: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """True stale-while-revalidate backed by RAM cache and GCS JSON snapshots.

    Never blocks a cold-start request on a stale snapshot: any existing GCS snapshot is
    returned immediately while a single-flight background thread refreshes it if older
    than `stale_after_sec`. Only computes synchronously when no snapshot exists at all.
    """
    cached = cache.get(key)
    if cached is not None:
        return cached

    snap, age = read_gcs_snapshot(blob_name)
    if snap is not None:
        cache.set(key, snap)
        if age > stale_after_sec:
            _trigger_swr_refresh(cache, key, blob_name, compute)
        return snap

    def _compute_and_persist() -> dict[str, Any]:
        fresh = compute()
        threading.Thread(target=_write_gcs_snapshot, args=(blob_name, fresh), daemon=True).start()
        return fresh

    return cache.get_or_compute(key, _compute_and_persist)


def _trigger_swr_refresh(
    cache: TTLCache[dict[str, Any]],
    key: Any,
    blob_name: str,
    compute: Callable[[], dict[str, Any]],
) -> None:
    with _swr_guard:
        if blob_name in _swr_refreshing:
            return
        _swr_refreshing.add(blob_name)

    def _refresh() -> None:
        try:
            fresh = compute()
            cache.set(key, fresh)
            _write_gcs_snapshot(blob_name, fresh)
        except (RuntimeError, ValueError, OSError, _GoogleAPIError) as exc:
            logger.warning("Background SWR refresh failed for %s: %s", blob_name, exc)
        finally:
            with _swr_guard:
                _swr_refreshing.discard(blob_name)

    threading.Thread(target=_refresh, daemon=True).start()


pair_bundle_cache: TTLCache[PairBundle] = TTLCache(max_size=64, ttl_seconds=1800.0)
meta_cache: TTLCache[dict[str, Any]] = TTLCache(max_size=64, ttl_seconds=1800.0)
metadata_cache: TTLCache[dict[str, Any]] = TTLCache(max_size=4, ttl_seconds=900.0)
champion_detail_cache: TTLCache[dict[str, Any]] = TTLCache(max_size=128, ttl_seconds=1800.0)
champion_items_cache: TTLCache[Any] = TTLCache(max_size=128, ttl_seconds=1800.0)
matchup_detail_cache: TTLCache[dict[str, Any]] = TTLCache(max_size=128, ttl_seconds=1800.0)


def clear_caches() -> None:
    """Clear all module-level analytics caches."""
    for c in (
        pair_bundle_cache,
        meta_cache,
        metadata_cache,
        champion_detail_cache,
        champion_items_cache,
        matchup_detail_cache,
    ):
        c.clear()
