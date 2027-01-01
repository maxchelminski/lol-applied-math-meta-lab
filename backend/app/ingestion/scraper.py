"""Multi-region stratified all-ranks Riot match & timeline scraper.

Saves daily Parquet partitions (local or GCS) ready for batch WPA & scaling scoring.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import importlib
import logging
import random
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

import pandas as pd

from app.config import get_settings
from app.ddragon import ddragon
from app.ingestion.riot_client import RiotAPIClient

logger = logging.getLogger(__name__)

ROLE_MAP = {"TOP": "TOP", "JUNGLE": "JUNGLE", "MIDDLE": "MID", "MID": "MID", "BOTTOM": "BOT", "ADC": "BOT", "UTILITY": "SUPPORT", "SUPPORT": "SUPPORT"}
TIER_TO_NUM = {"IRON": 1.0, "BRONZE": 2.0, "SILVER": 3.0, "GOLD": 4.0, "PLATINUM": 5.0, "EMERALD": 6.0, "DIAMOND": 7.0, "MASTER": 8.0, "GRANDMASTER": 9.0, "CHALLENGER": 10.0}
DISTRIBUTION: dict[str, dict[str, float]] = {
    "IRON": {"I": 2.7, "II": 3.4, "III": 3.6, "IV": 3.9},
    "BRONZE": {"I": 3.4, "II": 4.2, "III": 4.2, "IV": 5.0},
    "SILVER": {"I": 3.7, "II": 5.1, "III": 5.5, "IV": 7.0},
    "GOLD": {"I": 2.7, "II": 4.3, "III": 5.4, "IV": 9.0},
    "PLATINUM": {"I": 1.7, "II": 2.6, "III": 3.4, "IV": 6.3},
    "EMERALD": {"I": 2.1, "II": 1.4, "III": 2.0, "IV": 4.2},
    "DIAMOND": {"I": 0.37, "II": 0.77, "III": 0.35, "IV": 0.93},
}
APEX_DISTRIBUTION = {"MASTER": 0.41, "GRANDMASTER": 0.043, "CHALLENGER": 0.02}


def _team_tags(participants: list[dict[str, Any]], duration_sec: int) -> dict[int, dict[str, bool]]:
    tags: dict[int, dict[str, bool]] = {}
    duration_min = max(1.0, duration_sec / 60.0)
    for tid in (100, 200):
        tp = [p for p in participants if p["teamId"] == tid]
        phys = sum(p.get("physicalDamageDealtToChampions", 0) for p in tp)
        magic = sum(p.get("magicDamageDealtToChampions", 0) for p in tp)
        heal_per_min = sum(p.get("totalHeal", 0) for p in tp) / duration_min
        dmg = max(1, phys + magic)
        tags[tid] = {"armor_heavy": phys / dmg >= 0.60, "ap_heavy": magic / dmg >= 0.45, "healing_heavy": heal_per_min >= 1500.0}
    return tags


def _parse_participants(
    info: dict[str, Any],
    match_id: str,
    match_date: dt.date,
    region: str,
    avg_tier: str,
) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]], dict[int, list[dict[str, Any]]]]:
    team_tags = _team_tags(info["participants"], int(info.get("gameDuration", 1800)))
    rows: list[dict[str, Any]] = []
    pid_map: dict[int, dict[str, Any]] = {}
    teams: dict[int, list[dict[str, Any]]] = {100: [], 200: []}
    for p in info["participants"]:
        tid = int(p["teamId"])
        enemy = team_tags[200 if tid == 100 else 100]
        styles = p.get("perks", {}).get("styles", [])
        prim_sel = styles[0].get("selections", []) if styles else []
        sec_sel = styles[1].get("selections", []) if len(styles) > 1 else []
        stat_perks = p.get("perks", {}).get("statPerks", {}) or {}
        ks_id = int(prim_sel[0].get("perk", 8010)) if prim_sel else 8010
        sec_id = int(styles[1].get("style", 8400)) if len(styles) > 1 else 8400
        def _sel_id(sels: list[dict[str, Any]], idx: int) -> int:
            return int(sels[idx].get("perk", 0)) if len(sels) > idx else 0
        row = {
            "match_id": match_id,
            "match_date": match_date,
            "region": region.lower(),
            "avg_tier": avg_tier,
            "team_id": tid,
            "puuid": p.get("puuid", ""),
            "champion_id": int(p["championId"]),
            "champion_name": p.get("championName", ""),
            "role": ROLE_MAP.get(p.get("teamPosition") or p.get("individualPosition") or "", "MID"),
            "win": bool(p["win"]),
            "kills": int(p.get("kills", 0)),
            "deaths": int(p.get("deaths", 0)),
            "assists": int(p.get("assists", 0)),
            "gold_earned": int(p.get("goldEarned", 0)),
            "cs": int(p.get("totalMinionsKilled", 0) + p.get("neutralMinionsKilled", 0)),
            "keystone_id": ks_id,
            "secondary_tree_id": sec_id,
            "primary_rune_1": _sel_id(prim_sel, 1),
            "primary_rune_2": _sel_id(prim_sel, 2),
            "primary_rune_3": _sel_id(prim_sel, 3),
            "secondary_rune_1": _sel_id(sec_sel, 0),
            "secondary_rune_2": _sel_id(sec_sel, 1),
            "stat_offense": int(stat_perks.get("offense", 0) or 0),
            "stat_flex": int(stat_perks.get("flex", 0) or 0),
            "stat_defense": int(stat_perks.get("defense", 0) or 0),
            "mastery_points": 0,
            "champ_games_played": 1,
            "enemy_armor_heavy": enemy["armor_heavy"],
            "enemy_ap_heavy": enemy["ap_heavy"],
            "enemy_healing_heavy": enemy["healing_heavy"],
        }
        rows.append(row)
        pid_map[int(p["participantId"])] = row
        teams[tid].append(row)
    return rows, pid_map, teams


def _slot_index(stype: str, pid: int, seen_start: set[int], seen_boots: set[int], counts: dict[int, int]) -> int | None:
    if stype == "starting" and pid not in seen_start:
        seen_start.add(pid)
        return 0
    if stype == "boots" and pid not in seen_boots:
        seen_boots.add(pid)
        return 1
    if stype == "completed" and counts[pid] < 5:
        idx = 2 + counts[pid]
        counts[pid] += 1
        return idx
    return None


def _update_objective_counts(ev: dict[str, Any], counts: dict[str, dict[int, float]]) -> None:
    etype = ev.get("type")
    if etype == "BUILDING_KILL" and ev.get("buildingType") == "TOWER_BUILDING":
        losing_team = int(ev.get("teamId", 0))
        if losing_team in (100, 200):
            counts["turret"][200 if losing_team == 100 else 100] += 1.0
    elif etype == "ELITE_MONSTER_KILL":
        kt = int(ev.get("killerTeamId", 0))
        if kt not in (100, 200):
            return
        counts["obj"][kt] += 1.0
        mtype = str(ev.get("monsterType", ""))
        if mtype == "DRAGON":
            counts["dragon"][kt] += 1.0
        elif mtype == "BARON_NASHOR":
            counts["baron"][kt] += 1.0
        elif mtype == "HORDE":
            counts["grub"][kt] += 1.0


def _frame_player_stats(pframes: dict[str, Any], pid_map: dict[int, dict[str, Any]]) -> tuple[dict[int, float], dict[int, float], dict[int, tuple[float, float, int]]]:
    tg: dict[int, float] = {100: 0.0, 200: 0.0}
    tx: dict[int, float] = {100: 0.0, 200: 0.0}
    by_pid: dict[int, tuple[float, float, int]] = {}
    for pid_s, pf in pframes.items():
        pid = int(pid_s)
        part = pid_map.get(pid)
        if not part:
            continue
        gold = float(pf.get("totalGold", 0))
        xp = float(pf.get("xp", 0))
        lvl = int(pf.get("level", 1))
        tg[part["team_id"]] += gold
        tx[part["team_id"]] += xp
        by_pid[pid] = (gold, xp, lvl)
    return tg, tx, by_pid


def _undo_last_item(
    ev: dict[str, Any],
    items: list[dict[str, Any]],
    last_item_idx: dict[tuple[int, int], list[tuple[int, int]]],
    seen_start: set[int],
    seen_boots: set[int],
    slot_counts: dict[int, int],
) -> None:
    pid = int(ev.get("participantId", 0))
    hist = last_item_idx.get((pid, int(ev.get("beforeId", 0))))
    if not hist:
        return
    row_idx, slot = hist.pop()
    items[row_idx] = {}
    if slot == 0:
        seen_start.discard(pid)
    elif slot == 1:
        seen_boots.discard(pid)
    elif slot >= 2:
        slot_counts[pid] = max(0, slot_counts[pid] - 1)


def _parse_timeline(
    timeline: dict[str, Any] | None,
    match_row: dict[str, Any],
    part_rows: list[dict[str, Any]],
    pid_map: dict[int, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not timeline or "info" not in timeline:
        return [], []
    items: list[dict[str, Any]] = []
    scaling: list[dict[str, Any]] = []
    obj_counts: dict[str, dict[int, float]] = {k: {100: 0.0, 200: 0.0} for k in ("obj", "turret", "dragon", "baron", "grub")}
    slot_counts: dict[int, int] = defaultdict(int)
    seen_boots, seen_start = set[int](), set[int]()
    last_item_idx: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    base = {k: match_row[k] for k in ("match_id", "match_date", "region", "avg_tier", "avg_rank_num")}
    role_opp = {(p["team_id"], p["role"]): pid for pid, p in pid_map.items()}
    prev_tg: dict[int, float] = {100: 0.0, 200: 0.0}
    prev_tx: dict[int, float] = {100: 0.0, 200: 0.0}
    prev_by_pid: dict[int, tuple[float, float, int]] = {}

    for frame in timeline["info"].get("frames", []):
        minute = int(round(frame.get("timestamp", 0) / 60000.0))
        tg, tx, by_pid = _frame_player_stats(frame.get("participantFrames", {}), pid_map)
        for ev in frame.get("events", []):
            etype = ev.get("type")
            if etype in ("ELITE_MONSTER_KILL", "BUILDING_KILL"):
                _update_objective_counts(ev, obj_counts)
            elif etype == "ITEM_UNDO":
                _undo_last_item(ev, items, last_item_idx, seen_start, seen_boots, slot_counts)
            elif etype == "ITEM_PURCHASED" and (part := pid_map.get(int(ev.get("participantId", 0)))):
                pid = int(ev["participantId"])
                iid = int(ev.get("itemId", 0))
                slot_opt = _slot_index(ddragon.get_item(iid).get("slot_type", "component"), pid, seen_start, seen_boots, slot_counts)
                if slot_opt is None:
                    continue
                tid = part["team_id"]
                etid = 200 if tid == 100 else 100
                # Use strictly pre-event frame[t-1] gold/XP to prevent post-purchase outcome leakage
                gd = prev_tg[tid] - prev_tg[etid]
                p_gold, p_xp, _ = prev_by_pid.get(pid, (0.0, 0.0, 1))
                o_gold, o_xp, _ = prev_by_pid.get(role_opp.get((etid, part["role"]), -1), (0.0, 0.0, 1))
                last_item_idx[(pid, iid)].append((len(items), slot_opt))
                items.append({
                    **base,
                    "champion_id": part["champion_id"],
                    "role": part["role"],
                    "item_id": iid,
                    "slot_index": slot_opt,
                    "timestamp_min": round(ev.get("timestamp", 0) / 60000.0, 2),
                    "game_state_context": "ahead" if gd >= 1000 else ("behind" if gd <= -1000 else "even"),
                    "enemy_armor_heavy": part["enemy_armor_heavy"],
                    "enemy_ap_heavy": part["enemy_ap_heavy"],
                    "enemy_healing_heavy": part["enemy_healing_heavy"],
                    "gold_diff": gd,
                    "xp_diff": prev_tx[tid] - prev_tx[etid],
                    "obj_diff": obj_counts["obj"][tid] - obj_counts["obj"][etid],
                    "turret_diff": obj_counts["turret"][tid] - obj_counts["turret"][etid],
                    "dragon_diff": obj_counts["dragon"][tid] - obj_counts["dragon"][etid],
                    "baron_diff": obj_counts["baron"][tid] - obj_counts["baron"][etid],
                    "grub_diff": obj_counts["grub"][tid] - obj_counts["grub"][etid],
                    "player_gold_diff": p_gold - o_gold,
                    "player_xp_diff": p_xp - o_xp,
                    "wp_before": 0.5,
                    "wp_after": 0.5,
                    "wpa": 0.0,
                    "win": part["win"],
                })
        if 2 <= minute <= 36 and minute % 2 == 0:
            for pid, part in pid_map.items():
                tid = part["team_id"]
                etid = 200 if tid == 100 else 100
                _, _, champ_lvl = by_pid.get(pid, (0.0, 0.0, 1))
                opp_pid = role_opp.get((etid, part["role"]), -1)
                _, _, opp_lvl = by_pid.get(opp_pid, (0.0, 0.0, 1))
                scaling.append({
                    **base,
                    "champion_id": part["champion_id"],
                    "role": part["role"],
                    "minute": minute,
                    "champ_level": champ_lvl,
                    "level_diff": float(champ_lvl - opp_lvl),
                    "gold_diff": tg[tid] - tg[etid],
                    "xp_diff": tx[tid] - tx[etid],
                    "turret_diff": obj_counts["turret"][tid] - obj_counts["turret"][etid],
                    "dragon_diff": obj_counts["dragon"][tid] - obj_counts["dragon"][etid],
                    "baron_diff": obj_counts["baron"][tid] - obj_counts["baron"][etid],
                    "grub_diff": obj_counts["grub"][tid] - obj_counts["grub"][etid],
                    "wp_t": 0.5,
                    "wp_t_plus_1": 0.5,
                    "delta_wp_per_min": 0.0,
                    "expected_wp": 0.5,
                    "actual_win": 1.0 if part["win"] else 0.0,
                    "causal_power_residual": 0.0,
                })
        prev_tg, prev_tx, prev_by_pid = tg, tx, by_pid
    return [row for row in items if row], scaling


def _build_pair_rows(teams: dict[int, list[dict[str, Any]]], match_date: dt.date, region: str, avg_tier: str, elo: float) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    base = {"match_date": match_date, "region": region.lower(), "avg_tier": avg_tier, "games": 1, "elo_sum": elo}
    for tid in (100, 200):
        allies = teams[tid]
        for i in range(len(allies)):
            for j in range(i + 1, len(allies)):
                a, b = allies[i], allies[j]
                w = int(bool(a["win"]))
                rows.append({**base, "champ_a": a["champion_id"], "role_a": a["role"], "champ_b": b["champion_id"], "role_b": b["role"], "relation": "synergy", "wins": w})
                rows.append({**base, "champ_a": b["champion_id"], "role_a": b["role"], "champ_b": a["champion_id"], "role_b": a["role"], "relation": "synergy", "wins": w})
    for a in teams[100]:
        for b in teams[200]:
            rows.append({**base, "champ_a": a["champion_id"], "role_a": a["role"], "champ_b": b["champion_id"], "role_b": b["role"], "relation": "counter", "wins": int(bool(a["win"]))})
            rows.append({**base, "champ_a": b["champion_id"], "role_a": b["role"], "champ_b": a["champion_id"], "role_b": a["role"], "relation": "counter", "wins": int(bool(b["win"]))})
    return rows


def parse_match_and_timeline(
    match: dict[str, Any],
    timeline: dict[str, Any] | None,
    region: str,
    avg_tier: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    info = match["info"]
    match_id = match["metadata"]["matchId"]
    end_ts = info.get("gameEndTimestamp") or (info["gameCreation"] + info["gameDuration"] * 1000)
    match_date = dt.datetime.fromtimestamp(end_ts / 1000, tz=dt.UTC).date()
    patch_parts = str(info.get("gameVersion", "14.24")).split(".")
    elo = TIER_TO_NUM.get(avg_tier, 4.0)
    match_row = {
        "match_id": match_id,
        "match_date": match_date,
        "patch": ".".join(patch_parts[:2]) if len(patch_parts) >= 2 else "14.24",
        "region": region.lower(),
        "avg_tier": avg_tier,
        "avg_rank_num": elo,
        "duration_sec": int(info.get("gameDuration", 1800)),
        "winning_team": 100 if any(p["teamId"] == 100 and p["win"] for p in info["participants"]) else 200,
    }
    part_rows, pid_map, teams = _parse_participants(info, match_id, match_date, region, avg_tier)
    item_rows, scaling_rows = _parse_timeline(timeline, match_row, part_rows, pid_map)
    pair_rows = _build_pair_rows(teams, match_date, region, avg_tier, elo)
    return match_row, part_rows, item_rows, scaling_rows, pair_rows


def fetch_existing_bq_match_ids(project_id: str, dataset: str, days_back: int = 14) -> set[str]:
    """Fetch recent match_ids from BigQuery to avoid re-scraping duplicates."""
    from google.api_core.exceptions import GoogleAPIError
    from google.cloud import bigquery

    if not project_id or not dataset:
        return set()
    try:
        bq = bigquery.Client(project=project_id)
        sql = (
            f"SELECT DISTINCT match_id FROM `{project_id}.{dataset}.matches` "  # noqa: S608 - config identifiers, parameterized days
            "WHERE match_date >= DATE_SUB(CURRENT_DATE(), INTERVAL @days DAY)"
        )
        cfg = bigquery.QueryJobConfig(query_parameters=[bigquery.ScalarQueryParameter("days", "INT64", max(1, int(days_back)))])
        ids = {str(r.match_id) for r in bq.query(sql, job_config=cfg).result() if r.match_id}
    except (GoogleAPIError, OSError, RuntimeError) as exc:
        logger.warning("Failed to fetch existing BigQuery match_ids: %s (continuing without dedup cache)", exc)
        return set()
    logger.info("Loaded %d existing match_id(s) from BigQuery (%d-day lookback)", len(ids), days_back)
    return ids


async def _collect_seeds(client: RiotAPIClient, region: str, seeds_target: int) -> list[tuple[str, str]]:
    seeds: list[tuple[str, str]] = []
    for tier, divs in DISTRIBUTION.items():
        for div, pct in divs.items():
            page = random.randint(1, 25)
            entries = await client.get_league_entries(region, tier, div, page=page)
            if not entries and page != 1:
                entries = await client.get_league_entries(region, tier, div, page=1)
            random.shuffle(entries)
            seeds.extend((e["puuid"], tier) for e in entries[: max(1, int(seeds_target * pct / 100.0))] if "puuid" in e)
    for tier, pct in APEX_DISTRIBUTION.items():
        need = int(seeds_target * pct / 100.0)
        if need >= 1:
            entries = await client.get_apex_league(region, tier)
            seeds.extend((e["puuid"], tier) for e in random.sample(entries, min(need, len(entries))) if "puuid" in e)
    return seeds


async def _discover_new_matches(
    client: RiotAPIClient,
    region: str,
    seeds: list[tuple[str, str]],
    days_back: int,
    max_matches: int,
    existing: set[str],
) -> dict[str, str]:
    start_time = int((dt.datetime.now(dt.UTC) - dt.timedelta(days=days_back)).timestamp())
    seen: dict[str, str] = {}
    skipped = 0
    for puuid, tier in seeds:
        for mid in await client.get_match_ids(region, puuid, count=20, start_time=start_time):
            if mid in existing:
                skipped += 1
                continue
            seen.setdefault(mid, tier)
            if len(seen) >= max_matches:
                break
        if len(seen) >= max_matches:
            break
    if skipped:
        logger.info("Region %s: skipped %d already-ingested match_id(s)", region, skipped)
    return seen


def _write_region_parquet(
    out_dir: Path,
    region: str,
    matches_buf: list[dict[str, Any]],
    parts_buf: list[dict[str, Any]],
    items_buf: list[dict[str, Any]],
    scaling_buf: list[dict[str, Any]],
    pairs_buf: list[dict[str, Any]],
) -> None:
    stamp = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")
    part_dir = out_dir / f"region={region}" / f"date={stamp}"
    part_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(matches_buf).to_parquet(part_dir / "matches.parquet", index=False)
    pd.DataFrame(parts_buf).to_parquet(part_dir / "participants.parquet", index=False)
    if items_buf:
        pd.DataFrame(items_buf).to_parquet(part_dir / "item_events_scored.parquet", index=False)
    if scaling_buf:
        pd.DataFrame(scaling_buf).to_parquet(part_dir / "scaling_minute_scored.parquet", index=False)
    if pairs_buf:
        df_pairs = (
            pd.DataFrame(pairs_buf)
            .groupby(["match_date", "region", "avg_tier", "champ_a", "role_a", "champ_b", "role_b", "relation"], as_index=False)
            .agg({"games": "sum", "wins": "sum", "elo_sum": "sum"})
        )
        df_pairs.to_parquet(part_dir / "pair_stats_daily.parquet", index=False)
    logger.info("Region %s complete: saved %d matches to %s", region, len(matches_buf), part_dir)


async def _next_seeds(
    client: RiotAPIClient,
    region: str,
    seeds_target: int,
    bfs_queue: deque[tuple[str, str]] | None,
    seen_puuids: set[str] | None,
) -> list[tuple[str, str]]:
    seeds: list[tuple[str, str]] = []
    if bfs_queue is not None and seen_puuids is not None:
        if len(seen_puuids) > 50_000:
            seen_puuids.clear()
        while bfs_queue and len(seeds) < seeds_target:
            puuid, tier = bfs_queue.popleft()
            if puuid not in seen_puuids:
                seen_puuids.add(puuid)
                seeds.append((puuid, tier))
    if len(seeds) < seeds_target:
        fresh = await _collect_seeds(client, region, seeds_target - len(seeds))
        if seen_puuids is not None:
            for puuid, _ in fresh:
                seen_puuids.add(puuid)
        seeds.extend(fresh)
    return seeds


async def _enrich_match_mastery(
    client: RiotAPIClient,
    region: str,
    participants: list[dict[str, Any]],
    seed_puuids: set[str],
    max_fetches: int = 2,
) -> tuple[int, list[str]]:
    """Populate cached mastery for all 10 players and fetch up to max_fetches uncached concurrently."""
    hits = 0
    uncached_seeds: list[dict[str, Any]] = []
    uncached_others: list[dict[str, Any]] = []
    for prow in participants:
        puuid = prow.get("puuid")
        if not puuid:
            continue
        cached = client.get_cached_mastery_points(puuid, prow["champion_id"])
        if cached is not None:
            prow["mastery_points"] = cached
            hits += 1
        elif puuid in seed_puuids:
            uncached_seeds.append(prow)
        else:
            uncached_others.append(prow)
    random.shuffle(uncached_others)
    to_fetch = (uncached_seeds + uncached_others)[:max_fetches]
    if not to_fetch:
        return hits, []
    maps = await asyncio.gather(*(client.fetch_player_mastery_map(region, prow["puuid"]) for prow in to_fetch))
    newly_fetched: list[str] = []
    for prow, mastery_map in zip(to_fetch, maps, strict=False):
        if mastery_map:
            prow["mastery_points"] = int(mastery_map.get(prow["champion_id"], 0))
            hits += 1
            newly_fetched.append(str(prow["puuid"]))
    return hits, newly_fetched


async def _fetch_and_parse_match(  # noqa: PLR0913 - bounded per-match worker
    client: RiotAPIClient,
    region: str,
    mid: str,
    tier: str,
    seed_puuids: set[str],
    sem: asyncio.Semaphore,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], int, list[str], str] | None:
    async with sem:
        match, timeline = await asyncio.gather(
            client.get_match(region, mid),
            client.get_timeline(region, mid),
        )
        if not match or match.get("info", {}).get("gameDuration", 0) < 900:
            return None
        m, p, it, sc, pr = parse_match_and_timeline(match, timeline, region, tier)
        hits, newly_fetched = await _enrich_match_mastery(client, region, p, seed_puuids, max_fetches=2)
        return m, p, it, sc, pr, hits, newly_fetched, mid


def _enqueue_bfs_candidates(
    bfs_queue: deque[tuple[str, str]],
    priority_puuids: list[tuple[str, str]],
    other_puuids: list[tuple[str, str]],
    max_len: int = 5_000,
) -> None:
    random.shuffle(other_puuids)
    for item in priority_puuids[: max(0, max_len - len(bfs_queue))]:
        bfs_queue.appendleft(item)
    space = max(0, max_len - len(bfs_queue))
    bfs_queue.extend(other_puuids[:space])


def _collect_puuids_for_bfs(
    participants: list[dict[str, Any]],
    newly_fetched: list[str],
    tier: str,
    seen_puuids: set[str],
    priority_puuids: list[tuple[str, str]],
    other_puuids: list[tuple[str, str]],
) -> None:
    fetched_set = set(newly_fetched)
    for prow in participants:
        puuid = prow["puuid"]
        if not puuid or puuid in seen_puuids:
            continue
        target = priority_puuids if puuid in fetched_set else other_puuids
        target.append((puuid, tier))


async def scrape_region(  # noqa: PLR0913 - scraper entry accepts optional BFS state
    client: RiotAPIClient,
    region: str,
    seeds_target: int,
    days_back: int,
    max_matches: int,
    out_dir: Path,
    existing_match_ids: set[str] | None = None,
    *,
    bfs_queue: deque[tuple[str, str]] | None = None,
    seen_puuids: set[str] | None = None,
    scraped_ids_out: list[str] | None = None,
) -> int:
    logger.info("Starting region=%s seeds=%d days=%d max_matches=%d (bfs_q=%d)", region, seeds_target, days_back, max_matches, len(bfs_queue) if bfs_queue is not None else 0)
    seeds = await _next_seeds(client, region, seeds_target, bfs_queue, seen_puuids)
    seed_puuids = {puuid for puuid, _ in seeds}
    seen = await _discover_new_matches(client, region, seeds, days_back, max_matches, existing_match_ids or set())
    if not seen:
        logger.warning("Region %s produced 0 new matches", region)
        return 0
    sem = asyncio.Semaphore(3)
    tasks = [_fetch_and_parse_match(client, region, mid, tier, seed_puuids, sem) for mid, tier in seen.items()]
    matches_buf, parts_buf, items_buf, scaling_buf, pairs_buf = [], [], [], [], []
    priority_puuids: list[tuple[str, str]] = []
    other_puuids: list[tuple[str, str]] = []
    mastery_hits = 0
    total_parts = 0
    done_count = 0
    for coro in asyncio.as_completed(tasks):
        done_count += 1
        res = await coro
        if res is None:
            continue
        m, p, it, sc, pr, hits, newly_fetched, mid = res
        mastery_hits += hits
        total_parts += len(p)
        if bfs_queue is not None and seen_puuids is not None:
            _collect_puuids_for_bfs(p, newly_fetched, seen[mid], seen_puuids, priority_puuids, other_puuids)
        matches_buf.append(m)
        parts_buf.extend(p)
        items_buf.extend(it)
        scaling_buf.extend(sc)
        pairs_buf.extend(pr)
        if scraped_ids_out is not None:
            scraped_ids_out.append(mid)
        if done_count % 25 == 0:
            logger.info("Region %s: scraped %d/%d matches (mastery %.1f%%)", region, done_count, len(seen), mastery_hits / max(1, total_parts) * 100.0)
    if bfs_queue is not None:
        _enqueue_bfs_candidates(bfs_queue, priority_puuids, other_puuids)
    if not matches_buf:
        logger.warning("Region %s produced 0 new matches", region)
        return 0
    logger.info("Region %s mastery coverage: %.1f%% (%d/%d)", region, mastery_hits / max(1, total_parts) * 100.0, mastery_hits, total_parts)
    _write_region_parquet(out_dir, region, matches_buf, parts_buf, items_buf, scaling_buf, pairs_buf)
    return len(matches_buf)


def load_scraped_parquet_into_duckdb(parquet_dir: Path, duckdb_path: str) -> None:
    """Load live daily Parquet partitions into DuckDB (strictly ignores demo/)."""
    from app.storage.repository import DuckDBRepository
    from app.storage.schema import TABLE_NAMES

    table_files = {t: sorted(parquet_dir.glob(f"region=*/date=*/{t}.parquet")) for t in TABLE_NAMES}
    if not table_files.get("matches"):
        logger.warning("Refusing to overwrite DuckDB (%s): 0 live matches parquet files found.", duckdb_path)
        return
    repo = DuckDBRepository(duckdb_path)
    for table in TABLE_NAMES:
        if not table_files[table]:
            continue
        combined = pd.concat([pd.read_parquet(f) for f in table_files[table]], ignore_index=True)
        if table == "matches":
            combined = combined.drop_duplicates(subset=["match_id"])
        repo.replace_table(table, combined)
        logger.info("Loaded %d live rows into DuckDB table %s", len(combined), table)


def _prune_uploaded_parquet(parquet_dir: Path, uploaded_files: list[Path]) -> None:
    for f in uploaded_files:
        f.unlink(missing_ok=True)
    for pattern in ("region=*/date=*", "region=*"):
        for d in sorted(parquet_dir.glob(pattern), reverse=True):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
    logger.info("Cleaned up %d uploaded local parquet file(s) from %s", len(uploaded_files), parquet_dir)


def load_scraped_parquet_into_bigquery(
    parquet_dir: Path,
    project_id: str,
    dataset: str,
    gcs_bucket: str = "",
    cleanup_local: bool = False,
) -> None:
    """Upload daily live Parquet partitions to GCS (optional) and append to BigQuery."""
    from google.cloud import bigquery

    from app.storage.schema import TABLE_NAMES

    if not sorted(parquet_dir.glob("region=*/date=*/matches.parquet")):
        logger.warning("No live matches.parquet found under %s/region=*/date=*/; skipping BigQuery load.", parquet_dir)
        return
    bq = bigquery.Client(project=project_id)
    gcs_storage = importlib.import_module("google.cloud.storage") if gcs_bucket else None
    bucket = gcs_storage.Client(project=project_id).bucket(gcs_bucket) if gcs_storage is not None else None
    batch_id = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    uploaded: list[Path] = []
    for table in TABLE_NAMES:
        files = sorted(parquet_dir.glob(f"region=*/date=*/{table}.parquet"))
        if not files:
            continue
        if bucket:
            for f in files:
                rel_parent = f.parent.relative_to(parquet_dir).as_posix()
                blob_name = f"parquet/{rel_parent}/{f.stem}_{batch_id}{f.suffix}" if cleanup_local else f"parquet/{f.relative_to(parquet_dir).as_posix()}"
                bucket.blob(blob_name).upload_from_filename(str(f))
        combined = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
        if table == "matches":
            combined = combined.drop_duplicates(subset=["match_id"])
        elif table == "participants" and "puuid" in combined.columns:
            combined = combined.drop_duplicates(subset=["match_id", "puuid"])
        table_id = f"{project_id}.{dataset}.{table}"
        bq.load_table_from_dataframe(combined, table_id, job_config=bigquery.LoadJobConfig(write_disposition=bigquery.WriteDisposition.WRITE_APPEND)).result()
        logger.info("Appended %d live rows into BigQuery %s", len(combined), table_id)
        if cleanup_local:
            for f in files:
                f.unlink(missing_ok=True)
        uploaded.extend(files)
    if cleanup_local and uploaded:
        _prune_uploaded_parquet(parquet_dir, uploaded)


async def _run_scrape_cycle(  # noqa: PLR0913 - passes persistent client and BFS state
    client: RiotAPIClient,
    args: argparse.Namespace,
    settings: Any,
    regions: list[str],
    existing: set[str] | None,
    *,
    bfs_queues: dict[str, deque[tuple[str, str]]] | None = None,
    seen_puuids: dict[str, set[str]] | None = None,
) -> int:
    pruned = client.prune_mastery_cache()
    if pruned:
        logger.info("Pruned %d expired mastery cache entries", pruned)
    scraped_ids: list[str] = []
    counts = await asyncio.gather(
        *[
            scrape_region(
                client,
                r,
                args.seeds_per_region,
                args.days,
                args.max_matches_per_region,
                settings.resolved_parquet_dir,
                existing,
                bfs_queue=bfs_queues.get(r) if bfs_queues is not None else None,
                seen_puuids=seen_puuids.get(r) if seen_puuids is not None else None,
                scraped_ids_out=scraped_ids,
            )
            for r in regions
        ]
    )
    total_new = sum(counts)
    logger.info("Scrape cycle complete: %d total new matches across %s", total_new, ",".join(regions))
    if args.load_duckdb:
        load_scraped_parquet_into_duckdb(settings.resolved_parquet_dir, str(settings.resolved_duckdb_path))
    if args.load_bigquery and total_new > 0:
        load_scraped_parquet_into_bigquery(settings.resolved_parquet_dir, settings.gcp_project_id, settings.bq_dataset, settings.gcs_bucket, args.cleanup_local)
        if existing is not None:
            existing.update(scraped_ids)
    elif existing is not None:
        existing.update(scraped_ids)
    if args.train and total_new > 0:
        from app.analytics.pipeline import run_training_pipeline
        run_training_pipeline()
    return total_new


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--regions", default="na1,euw1,kr")
    parser.add_argument("--seeds-per-region", type=int, default=300)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--max-matches-per-region", type=int, default=500)
    parser.add_argument("--load-duckdb", action="store_true")
    parser.add_argument("--load-bigquery", action="store_true")
    parser.add_argument("--cleanup-local", action="store_true")
    parser.add_argument("--loop-sleep-sec", type=int, default=0)
    parser.add_argument("--train", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    if not settings.riot_api_key:
        raise SystemExit("RIOT_API_KEY is required to run the live scraper. Use seed_demo for local dev.")

    await ddragon.refresh()
    regions = [r.strip() for r in args.regions.split(",") if r.strip()]
    existing = (
        fetch_existing_bq_match_ids(settings.gcp_project_id, settings.bq_dataset, max(14, args.days + 7))
        if args.load_bigquery and settings.gcp_project_id and settings.bq_dataset
        else None
    )
    bfs_queues: dict[str, deque[tuple[str, str]]] = {r: deque() for r in regions}
    seen_puuids: dict[str, set[str]] = {r: set() for r in regions}
    mastery_cache_path = settings.resolved_parquet_dir.parent / "mastery_cache.sqlite"
    client = RiotAPIClient(settings.riot_api_key, mastery_cache_path=mastery_cache_path)
    try:
        if args.loop_sleep_sec > 0:
            cycle = 0
            while True:
                cycle += 1
                logger.info("=== Starting continuous scrape cycle #%d ===", cycle)
                try:
                    await _run_scrape_cycle(client, args, settings, regions, existing, bfs_queues=bfs_queues, seen_puuids=seen_puuids)
                except Exception:  # noqa: BLE001 - top-level daemon loop must recover from transient cycle errors
                    logger.exception("Scrape cycle #%d failed; will retry after sleep", cycle)
                await asyncio.sleep(args.loop_sleep_sec)
        else:
            await _run_scrape_cycle(client, args, settings, regions, existing, bfs_queues=bfs_queues, seen_puuids=seen_puuids)
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
