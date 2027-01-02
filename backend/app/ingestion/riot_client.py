"""Async Riot API client with independent per-region token-bucket rate limiters."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
import zlib
from collections import OrderedDict
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

PLATFORM_TO_ROUTING = {
    "na1": "americas",
    "br1": "americas",
    "la1": "americas",
    "la2": "americas",
    "euw1": "europe",
    "eun1": "europe",
    "tr1": "europe",
    "ru": "europe",
    "kr": "asia",
    "jp1": "asia",
    "oc1": "sea",
    "ph2": "sea",
    "sg2": "sea",
    "th2": "sea",
    "tw2": "sea",
    "vn2": "sea",
}


class TokenBucket:
    """Simple async rate limiter supporting Riot's 100 req / 120s and 20 req / 1s personal key limits."""

    def __init__(self, rate_per_sec: float = 0.8, capacity: float = 15.0) -> None:
        self.rate = rate_per_sec
        self.capacity = capacity
        self.tokens = capacity
        self.updated_at = time.monotonic()
        self._pause_until = 0.0
        self._lock = asyncio.Lock()

    async def backoff(self, seconds: float) -> None:
        async with self._lock:
            self._pause_until = max(self._pause_until, time.monotonic() + max(0.0, seconds))
            self.tokens = 0.0

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                if now < self._pause_until:
                    wait_time = self._pause_until - now
                else:
                    elapsed = now - self.updated_at
                    self.updated_at = now
                    self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
                    if self.tokens >= 1.0:
                        self.tokens -= 1.0
                        return
                    wait_time = (1.0 - self.tokens) / self.rate
            await asyncio.sleep(wait_time)


class MasteryCache:
    """Bounded in-memory LRU + optional SQLite persistent full-roster mastery cache."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        ttl_sec: int = 4 * 86_400,
        max_mem_entries: int = 512,
    ) -> None:
        self.ttl_sec = ttl_sec
        self.max_mem_entries = max_mem_entries
        self._mem: OrderedDict[str, tuple[int, dict[int, int]]] = OrderedDict()
        self._conn: sqlite3.Connection | None = None
        if db_path is not None:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(db_path))
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA cache_size=-2000;")
            self._conn.execute("PRAGMA temp_store=FILE;")
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS player_mastery ("
                "puuid TEXT PRIMARY KEY, "
                "fetched_at INTEGER NOT NULL, "
                "payload TEXT NOT NULL)"
            )
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_player_mastery_ts ON player_mastery (fetched_at)")
            self._conn.commit()

    def _remember(self, puuid: str, fetched_at: int, mastery_map: dict[int, int]) -> None:
        self._mem[puuid] = (fetched_at, mastery_map)
        self._mem.move_to_end(puuid)
        while len(self._mem) > self.max_mem_entries:
            self._mem.popitem(last=False)

    def get(self, puuid: str) -> dict[int, int] | None:
        now = int(time.time())
        mem_entry = self._mem.get(puuid)
        if mem_entry is not None:
            fetched_at, mastery_map = mem_entry
            if now - fetched_at <= self.ttl_sec:
                self._mem.move_to_end(puuid)
                return mastery_map
            del self._mem[puuid]
            return None
        if self._conn is None:
            return None
        row = self._conn.execute(
            "SELECT fetched_at, payload FROM player_mastery WHERE puuid = ?",
            (puuid,),
        ).fetchone()
        if row is None:
            return None
        fetched_at_db, raw_payload = int(row[0]), row[1]
        if now - fetched_at_db > self.ttl_sec:
            return None
        payload = zlib.decompress(raw_payload).decode("utf-8") if isinstance(raw_payload, (bytes, bytearray)) else str(raw_payload)
        raw = json.loads(payload)
        parsed = {int(k): int(v) for k, v in raw.items()}
        self._remember(puuid, fetched_at_db, parsed)
        return parsed

    def put(self, puuid: str, mastery_map: dict[int, int]) -> None:
        now = int(time.time())
        self._remember(puuid, now, mastery_map)
        if self._conn is not None:
            payload = zlib.compress(
                json.dumps({str(k): v for k, v in mastery_map.items()}, separators=(",", ":")).encode("utf-8"),
                level=1,
            )
            self._conn.execute(
                "INSERT INTO player_mastery (puuid, fetched_at, payload) VALUES (?, ?, ?) "
                "ON CONFLICT(puuid) DO UPDATE SET fetched_at = excluded.fetched_at, payload = excluded.payload",
                (puuid, now, payload),
            )
            self._conn.commit()

    def prune_expired(self) -> int:
        cutoff = int(time.time()) - self.ttl_sec
        expired_mem = [k for k, (ts, _) in self._mem.items() if ts < cutoff]
        for k in expired_mem:
            del self._mem[k]
        if self._conn is None:
            return len(expired_mem)
        cur = self._conn.execute("DELETE FROM player_mastery WHERE fetched_at < ?", (cutoff,))
        self._conn.commit()
        if cur.rowcount:
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        return max(len(expired_mem), int(cur.rowcount or 0))

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


class RiotAPIClient:
    """Multi-region Riot API client with per-routing-cluster rate limits and full-roster mastery cache."""

    def __init__(
        self,
        api_key: str,
        max_retries: int = 4,
        *,
        mastery_cache_path: Path | None = None,
    ) -> None:
        self.api_key = api_key
        self.max_retries = max_retries
        self._limiters: dict[str, TokenBucket] = {}
        self._mastery_cache = MasteryCache(mastery_cache_path)
        self._client = httpx.AsyncClient(
            headers={"X-Riot-Token": api_key},
            timeout=20.0,
        )

    def _limiter(self, host_key: str) -> TokenBucket:
        if host_key not in self._limiters:
            # 3 burst + 120 * 0.79 = 97.8 req / 120s (< Riot's 100/120s rolling cap)
            self._limiters[host_key] = TokenBucket(rate_per_sec=0.79, capacity=3.0)
        return self._limiters[host_key]

    async def close(self) -> None:
        self._mastery_cache.close()
        await self._client.aclose()

    def prune_mastery_cache(self) -> int:
        return self._mastery_cache.prune_expired()

    async def _get(self, host_key: str, url: str, params: dict[str, Any] | None = None) -> Any:
        limiter = self._limiter(host_key)
        http_attempts = 0
        rate_limit_hits = 0
        while http_attempts < self.max_retries:
            await limiter.acquire()
            try:
                resp = await self._client.get(url, params=params)
                if resp.status_code == 429:
                    rate_limit_hits += 1
                    try:
                        retry_after = float(resp.headers.get("Retry-After", "5"))
                    except ValueError:
                        retry_after = 5.0
                    logger.warning("429 on %s; shared backoff %.1fs", host_key, retry_after)
                    await limiter.backoff(retry_after + 0.5)
                    if rate_limit_hits >= 4:
                        logger.warning("Too many 429s on %s for %s; skipping", host_key, url)
                        return None
                    continue
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                return resp.json()
            except httpx.HTTPError as exc:
                http_attempts += 1
                if http_attempts >= self.max_retries:
                    logger.warning("Failed %s after %d attempts: %s", url, self.max_retries, exc)
                    return None
                await asyncio.sleep(2.0 ** (http_attempts - 1))
        return None

    async def get_league_entries(
        self,
        platform: str,
        tier: str,
        division: str,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        url = f"https://{platform}.api.riotgames.com/lol/league/v4/entries/RANKED_SOLO_5x5/{tier}/{division}"
        data = await self._get(platform, url, params={"page": page})
        return list(data) if isinstance(data, list) else []

    async def get_apex_league(self, platform: str, tier: str) -> list[dict[str, Any]]:
        endpoint = {
            "MASTER": "masterleagues",
            "GRANDMASTER": "grandmasterleagues",
            "CHALLENGER": "challengerleagues",
        }[tier.upper()]
        url = f"https://{platform}.api.riotgames.com/lol/league/v4/{endpoint}/by-queue/RANKED_SOLO_5x5"
        data = await self._get(platform, url)
        entries = data.get("entries", []) if isinstance(data, dict) else []
        return list(entries)

    async def get_match_ids(
        self,
        platform: str,
        puuid: str,
        count: int = 20,
        start_time: int | None = None,
    ) -> list[str]:
        routing = PLATFORM_TO_ROUTING[platform.lower()]
        url = f"https://{routing}.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids"
        params: dict[str, Any] = {"queue": 420, "count": count}
        if start_time is not None:
            params["startTime"] = start_time
        data = await self._get(routing, url, params=params)
        return data or []

    async def get_match(self, platform: str, match_id: str) -> dict[str, Any] | None:
        routing = PLATFORM_TO_ROUTING[platform.lower()]
        url = f"https://{routing}.api.riotgames.com/lol/match/v5/matches/{match_id}"
        data = await self._get(routing, url)
        return data if isinstance(data, dict) else None

    async def get_timeline(self, platform: str, match_id: str) -> dict[str, Any] | None:
        routing = PLATFORM_TO_ROUTING[platform.lower()]
        url = f"https://{routing}.api.riotgames.com/lol/match/v5/matches/{match_id}/timeline"
        data = await self._get(routing, url)
        return data if isinstance(data, dict) else None

    def get_cached_mastery_points(self, puuid: str, champion_id: int) -> int | None:
        cached = self._mastery_cache.get(puuid)
        if cached is None:
            return None
        return int(cached.get(champion_id, 0))

    async def fetch_player_mastery_map(self, platform: str, puuid: str) -> dict[int, int]:
        cached = self._mastery_cache.get(puuid)
        if cached is not None:
            return cached
        url = (
            f"https://{platform}.api.riotgames.com/lol/champion-mastery/v4/"
            f"champion-masteries/by-puuid/{puuid}"
        )
        data = await self._get(platform, url)
        if not isinstance(data, list):
            return {}
        mastery_map = {
            int(entry["championId"]): int(entry.get("championPoints", 0))
            for entry in data
            if isinstance(entry, dict) and "championId" in entry
        }
        self._mastery_cache.put(puuid, mastery_map)
        return mastery_map

    async def get_champion_mastery_points(self, platform: str, puuid: str, champion_id: int) -> int:
        mastery_map = await self.fetch_player_mastery_map(platform, puuid)
        return int(mastery_map.get(champion_id, 0))
