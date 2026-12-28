"""Async Riot API client with independent per-region token-bucket rate limiters."""

from __future__ import annotations

import asyncio
import logging
import time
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
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = now - self.updated_at
                self.updated_at = now
                self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
                wait_time = (1.0 - self.tokens) / self.rate
            await asyncio.sleep(wait_time)


class RiotAPIClient:
    """Multi-region Riot API client with per-routing-cluster rate limits and mastery cache."""

    def __init__(self, api_key: str, max_retries: int = 4) -> None:
        self.api_key = api_key
        self.max_retries = max_retries
        self._limiters: dict[str, TokenBucket] = {}
        self._mastery_cache: dict[tuple[str, int], int] = {}
        self._client = httpx.AsyncClient(
            headers={"X-Riot-Token": api_key},
            timeout=20.0,
        )

    def _limiter(self, host_key: str) -> TokenBucket:
        if host_key not in self._limiters:
            # Conservative rate for Personal API Key: ~96 req / 2 min per routing cluster
            self._limiters[host_key] = TokenBucket(rate_per_sec=0.78, capacity=15.0)
        return self._limiters[host_key]

    async def close(self) -> None:
        await self._client.aclose()

    async def _get(self, host_key: str, url: str, params: dict[str, Any] | None = None) -> Any:
        limiter = self._limiter(host_key)
        for attempt in range(self.max_retries):
            await limiter.acquire()
            try:
                resp = await self._client.get(url, params=params)
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", "5"))
                    logger.warning("429 on %s; sleeping %.1fs", host_key, retry_after)
                    await asyncio.sleep(retry_after + 0.5)
                    continue
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                return resp.json()
            except httpx.HTTPError as exc:
                if attempt == self.max_retries - 1:
                    logger.warning("Failed %s after %d attempts: %s", url, self.max_retries, exc)
                    return None
                await asyncio.sleep(2.0 ** attempt)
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

    async def get_champion_mastery_points(self, platform: str, puuid: str, champion_id: int) -> int:
        key = (puuid, champion_id)
        if key in self._mastery_cache:
            return self._mastery_cache[key]
        url = (
            f"https://{platform}.api.riotgames.com/lol/champion-mastery/v4/"
            f"champion-masteries/by-puuid/{puuid}/by-champion/{champion_id}"
        )
        data = await self._get(platform, url)
        points = int((data or {}).get("championPoints", 0))
        self._mastery_cache[key] = points
        return points
