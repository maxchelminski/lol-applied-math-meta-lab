"""Multi-region stratified all-ranks Riot match & timeline scraper.

Saves daily Parquet partitions (local or GCS) ready for batch WPA & scaling scoring.
Usage:
    python -m app.ingestion.scraper --regions na1,euw1,kr --seeds-per-region 600 --days 14
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import logging
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

from app.config import get_settings
from app.ddragon import ddragon
from app.ingestion.riot_client import RiotAPIClient

logger = logging.getLogger(__name__)

ROLE_MAP = {
    "TOP": "TOP",
    "JUNGLE": "JUNGLE",
    "MIDDLE": "MID",
    "MID": "MID",
    "BOTTOM": "BOT",
    "ADC": "BOT",
    "UTILITY": "SUPPORT",
    "SUPPORT": "SUPPORT",
}

TIER_TO_NUM = {
    "IRON": 1.0,
    "BRONZE": 2.0,
    "SILVER": 3.0,
    "GOLD": 4.0,
    "PLATINUM": 5.0,
    "EMERALD": 6.0,
    "DIAMOND": 7.0,
    "MASTER": 8.0,
    "GRANDMASTER": 9.0,
    "CHALLENGER": 10.0,
}

# All-ranks stratified distribution matching true ranked ladder (from league-spectral-topology)
DISTRIBUTION: dict[str, dict[str, float]] = {
    "IRON": {"I": 2.7, "II": 3.4, "III": 3.6, "IV": 3.9},
    "BRONZE": {"I": 3.4, "II": 4.2, "III": 4.2, "IV": 5.0},
    "SILVER": {"I": 3.7, "II": 5.1, "III": 5.5, "IV": 7.0},
    "GOLD": {"I": 2.7, "II": 4.3, "III": 5.4, "IV": 9.0},
    "PLATINUM": {"I": 1.7, "II": 2.6, "III": 3.4, "IV": 6.3},
    "EMERALD": {"I": 2.1, "II": 1.4, "III": 2.0, "IV": 4.2},
    "DIAMOND": {"I": 0.37, "II": 0.77, "III": 0.35, "IV": 0.93},
}

APEX_DISTRIBUTION = {
    "MASTER": 0.41,
    "GRANDMASTER": 0.043,
    "CHALLENGER": 0.02,
}


def parse_match_and_timeline(
    match: dict[str, Any],
    timeline: dict[str, Any] | None,
    region: str,
    avg_tier: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    info = match["info"]
    match_id = match["metadata"]["matchId"]
    end_ts = info.get("gameEndTimestamp") or (info["gameCreation"] + info["gameDuration"] * 1000)
    match_date = dt.datetime.fromtimestamp(end_ts / 1000, tz=dt.timezone.utc).date()
    patch_parts = str(info.get("gameVersion", "14.24")).split(".")
    patch = ".".join(patch_parts[:2]) if len(patch_parts) >= 2 else "14.24"
    duration_sec = int(info.get("gameDuration", 1800))
    winning_team = 100 if any(p["teamId"] == 100 and p["win"] for p in info["participants"]) else 200
    avg_rank_num = TIER_TO_NUM.get(avg_tier, 4.0)

    match_row = {
        "match_id": match_id,
        "match_date": match_date,
        "patch": patch,
        "region": region.lower(),
        "avg_tier": avg_tier,
        "avg_rank_num": avg_rank_num,
        "duration_sec": duration_sec,
        "winning_team": winning_team,
    }

    # Estimate enemy damage/healing profiles from participants
    team_tags: dict[int, dict[str, bool]] = {100: {}, 200: {}}
    for tid in (100, 200):
        team_p = [p for p in info["participants"] if p["teamId"] == tid]
        total_phys = sum(p.get("physicalDamageDealtToChampions", 0) for p in team_p)
        total_magic = sum(p.get("magicDamageDealtToChampions", 0) for p in team_p)
        total_heal = sum(p.get("totalHeal", 0) for p in team_p)
        total_dmg = max(1, total_phys + total_magic)
        team_tags[tid] = {
            "armor_heavy": (total_phys / total_dmg) >= 0.60,
            "ap_heavy": (total_magic / total_dmg) >= 0.45,
            "healing_heavy": total_heal >= 45000,
        }

    participants_rows: list[dict[str, Any]] = []
    pid_to_part: dict[int, dict[str, Any]] = {}
    team_players: dict[int, list[dict[str, Any]]] = {100: [], 200: []}

    for p in info["participants"]:
        tid = int(p["teamId"])
        enemy_tid = 200 if tid == 100 else 100
        role = ROLE_MAP.get(p.get("teamPosition") or p.get("individualPosition") or "", "MID")
        perks = p.get("perks", {})
        styles = perks.get("styles", [])
        keystone_id = 8010
        secondary_tree_id = 8400
        if styles:
            sel = styles[0].get("selections", [])
            if sel:
                keystone_id = int(sel[0].get("perk", keystone_id))
            if len(styles) > 1:
                secondary_tree_id = int(styles[1].get("style", secondary_tree_id))

        prow = {
            "match_id": match_id,
            "match_date": match_date,
            "region": region.lower(),
            "avg_tier": avg_tier,
            "team_id": tid,
            "puuid": p.get("puuid", ""),
            "champion_id": int(p["championId"]),
            "champion_name": p.get("championName", ""),
            "role": role,
            "win": bool(p["win"]),
            "kills": int(p.get("kills", 0)),
            "deaths": int(p.get("deaths", 0)),
            "assists": int(p.get("assists", 0)),
            "gold_earned": int(p.get("goldEarned", 0)),
            "cs": int(p.get("totalMinionsKilled", 0) + p.get("neutralMinionsKilled", 0)),
            "keystone_id": keystone_id,
            "secondary_tree_id": secondary_tree_id,
            "mastery_points": 0,
            "champ_games_played": 1,
            "enemy_armor_heavy": team_tags[enemy_tid]["armor_heavy"],
            "enemy_ap_heavy": team_tags[enemy_tid]["ap_heavy"],
            "enemy_healing_heavy": team_tags[enemy_tid]["healing_heavy"],
        }
        participants_rows.append(prow)
        pid_to_part[int(p["participantId"])] = prow
        team_players[tid].append(prow)

    # Parse timeline into item completion slots and minute frames
    item_rows: list[dict[str, Any]] = []
    scaling_rows: list[dict[str, Any]] = []
    if timeline and "info" in timeline:
        frames = timeline["info"].get("frames", [])
        obj_diff_by_team: dict[int, float] = {100: 0.0, 200: 0.0}
        slot_counts: dict[int, int] = defaultdict(int)
        seen_boots: set[int] = set()
        seen_starting: set[int] = set()

        for frame in frames:
            ts_min = frame.get("timestamp", 0) / 60000.0
            minute = int(round(ts_min))
            pframes = frame.get("participantFrames", {})

            team_gold = {100: 0.0, 200: 0.0}
            team_xp = {100: 0.0, 200: 0.0}
            for pid_str, pf in pframes.items():
                pid = int(pid_str)
                part = pid_to_part.get(pid)
                if not part:
                    continue
                tid = part["team_id"]
                team_gold[tid] += float(pf.get("totalGold", 0))
                team_xp[tid] += float(pf.get("xp", 0))

            for ev in frame.get("events", []):
                if ev.get("type") == "ELITE_MONSTER_KILL":
                    killer_team = int(ev.get("killerTeamId", 0))
                    if killer_team in (100, 200):
                        obj_diff_by_team[killer_team] += 1.0
                elif ev.get("type") == "ITEM_PURCHASED":
                    pid = int(ev.get("participantId", 0))
                    part = pid_to_part.get(pid)
                    if not part:
                        continue
                    iid = int(ev.get("itemId", 0))
                    imeta = ddragon.get_item(iid)
                    stype = imeta.get("slot_type", "component")
                    if stype == "starting" and pid not in seen_starting:
                        slot_index = 0
                        seen_starting.add(pid)
                    elif stype == "boots" and pid not in seen_boots:
                        slot_index = 1
                        seen_boots.add(pid)
                    elif stype == "completed" and slot_counts[pid] < 5:
                        slot_index = 2 + slot_counts[pid]
                        slot_counts[pid] += 1
                    else:
                        continue

                    tid = part["team_id"]
                    enemy_tid = 200 if tid == 100 else 100
                    gdiff = team_gold[tid] - team_gold[enemy_tid]
                    xdiff = team_xp[tid] - team_xp[enemy_tid]
                    odiff = obj_diff_by_team[tid] - obj_diff_by_team[enemy_tid]
                    ctx = "ahead" if gdiff >= 1000 else ("behind" if gdiff <= -1000 else "even")
                    item_rows.append({
                        "match_id": match_id,
                        "match_date": match_date,
                        "region": region.lower(),
                        "avg_tier": avg_tier,
                        "champion_id": part["champion_id"],
                        "role": part["role"],
                        "item_id": iid,
                        "slot_index": slot_index,
                        "timestamp_min": round(ev.get("timestamp", 0) / 60000.0, 2),
                        "game_state_context": ctx,
                        "enemy_armor_heavy": part["enemy_armor_heavy"],
                        "enemy_ap_heavy": part["enemy_ap_heavy"],
                        "enemy_healing_heavy": part["enemy_healing_heavy"],
                        "gold_diff": gdiff,
                        "xp_diff": xdiff,
                        "obj_diff": odiff,
                        "avg_rank_num": avg_rank_num,
                        "wp_before": 0.5,
                        "wp_after": 0.5,
                        "wpa": 0.0,
                        "win": part["win"],
                    })

            if 10 <= minute <= 40 and minute % 2 == 0:
                for part in participants_rows:
                    tid = part["team_id"]
                    enemy_tid = 200 if tid == 100 else 100
                    scaling_rows.append({
                        "match_id": match_id,
                        "match_date": match_date,
                        "region": region.lower(),
                        "avg_tier": avg_tier,
                        "champion_id": part["champion_id"],
                        "role": part["role"],
                        "minute": minute,
                        "gold_diff": team_gold[tid] - team_gold[enemy_tid],
                        "xp_diff": team_xp[tid] - team_xp[enemy_tid],
                        "avg_rank_num": avg_rank_num,
                        "wp_t": 0.5,
                        "wp_t_plus_1": 0.5,
                        "delta_wp_per_min": 0.0,
                        "expected_wp": 0.5,
                        "actual_win": 1.0 if part["win"] else 0.0,
                        "causal_power_residual": 0.0,
                    })

    # Daily pair stats: ALL ally synergies + ALL 5x5 opposing-role counters
    # (preserving role_a & role_b enables MachineLoLing 5-role cross-lane blindability)
    pair_rows: list[dict[str, Any]] = []
    for tid in (100, 200):
        ally_list = team_players[tid]
        for i in range(len(ally_list)):
            for j in range(i + 1, len(ally_list)):
                a, b = ally_list[i], ally_list[j]
                w = 1 if a["win"] else 0
                pair_rows.append({
                    "match_date": match_date,
                    "region": region.lower(),
                    "avg_tier": avg_tier,
                    "champ_a": a["champion_id"],
                    "role_a": a["role"],
                    "champ_b": b["champion_id"],
                    "role_b": b["role"],
                    "relation": "synergy",
                    "games": 1,
                    "wins": w,
                    "elo_sum": avg_rank_num,
                })
                pair_rows.append({
                    "match_date": match_date,
                    "region": region.lower(),
                    "avg_tier": avg_tier,
                    "champ_a": b["champion_id"],
                    "role_a": b["role"],
                    "champ_b": a["champion_id"],
                    "role_b": a["role"],
                    "relation": "synergy",
                    "games": 1,
                    "wins": w,
                    "elo_sum": avg_rank_num,
                })

    # All 5x5 opposing pairs (same-lane AND cross-role)
    for a in team_players[100]:
        for b in team_players[200]:
            pair_rows.append({
                "match_date": match_date,
                "region": region.lower(),
                "avg_tier": avg_tier,
                "champ_a": a["champion_id"],
                "role_a": a["role"],
                "champ_b": b["champion_id"],
                "role_b": b["role"],
                "relation": "counter",
                "games": 1,
                "wins": 1 if a["win"] else 0,
                "elo_sum": avg_rank_num,
            })
            pair_rows.append({
                "match_date": match_date,
                "region": region.lower(),
                "avg_tier": avg_tier,
                "champ_a": b["champion_id"],
                "role_a": b["role"],
                "champ_b": a["champion_id"],
                "role_b": a["role"],
                "relation": "counter",
                "games": 1,
                "wins": 1 if b["win"] else 0,
                "elo_sum": avg_rank_num,
            })

    return match_row, participants_rows, item_rows, scaling_rows, pair_rows


def fetch_existing_bq_match_ids(project_id: str, dataset: str, days_back: int = 14) -> set[str]:
    """Fetch recent match_ids from BigQuery to avoid re-scraping duplicates."""
    from google.cloud import bigquery

    if not project_id or not dataset:
        return set()
    try:
        bq = bigquery.Client(project=project_id)
        query = (
            f"SELECT DISTINCT match_id FROM `{project_id}.{dataset}.matches` "
            "WHERE match_date >= DATE_SUB(CURRENT_DATE(), INTERVAL @days DAY)"
        )
        job_config = bigquery.QueryJobConfig(
            query_parameters=[bigquery.ScalarQueryParameter("days", "INT64", max(1, int(days_back)))]
        )
        rows = bq.query(query, job_config=job_config).result()
        ids = {str(r.match_id) for r in rows if r.match_id}
        logger.info("Loaded %d existing match_id(s) from BigQuery (%d-day lookback)", len(ids), days_back)
        return ids
    except Exception as exc:
        logger.warning("Failed to fetch existing BigQuery match_ids: %s (continuing without dedup cache)", exc)
        return set()


async def scrape_region(
    client: RiotAPIClient,
    region: str,
    seeds_target: int,
    days_back: int,
    max_matches: int,
    out_dir: Path,
    existing_match_ids: set[str] | None = None,
) -> int:
    logger.info("Starting region=%s seeds=%d days=%d max_matches=%d", region, seeds_target, days_back, max_matches)
    existing = existing_match_ids or set()
    seeds: list[tuple[str, str]] = []
    for tier, divs in DISTRIBUTION.items():
        for div, pct in divs.items():
            need = max(1, int(seeds_target * pct / 100.0))
            entries = await client.get_league_entries(region, tier, div, page=1)
            random.shuffle(entries)
            for e in entries[:need]:
                if "puuid" in e:
                    seeds.append((e["puuid"], tier))
    for tier, pct in APEX_DISTRIBUTION.items():
        need = int(seeds_target * pct / 100.0)
        if need < 1:
            continue
        entries = await client.get_apex_league(region, tier)
        for e in random.sample(entries, min(need, len(entries))):
            if "puuid" in e:
                seeds.append((e["puuid"], tier))

    start_time = int((dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_back)).timestamp())
    seen_matches: dict[str, str] = {}
    skipped_existing = 0
    for puuid, tier in seeds:
        mids = await client.get_match_ids(region, puuid, count=10, start_time=start_time)
        for mid in mids:
            if mid in existing:
                skipped_existing += 1
                continue
            if mid not in seen_matches:
                seen_matches[mid] = tier
            if len(seen_matches) >= max_matches:
                break
        if len(seen_matches) >= max_matches:
            break

    if skipped_existing:
        logger.info("Region %s: skipped %d already-ingested match_id(s)", region, skipped_existing)

    matches_buf, parts_buf, items_buf, scaling_buf, pairs_buf = [], [], [], [], []
    for idx, (mid, tier) in enumerate(seen_matches.items(), 1):
        match = await client.get_match(region, mid)
        if not match or match.get("info", {}).get("gameDuration", 0) < 900:
            continue
        timeline = await client.get_timeline(region, mid)
        m, p, it, sc, pr = parse_match_and_timeline(match, timeline, region, tier)
        matches_buf.append(m)
        parts_buf.extend(p)
        items_buf.extend(it)
        scaling_buf.extend(sc)
        pairs_buf.extend(pr)
        if existing_match_ids is not None:
            existing_match_ids.add(mid)
        if idx % 25 == 0:
            logger.info("Region %s: scraped %d/%d matches", region, idx, len(seen_matches))

    if not matches_buf:
        logger.warning("Region %s produced 0 new matches", region)
        return 0

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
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
    return len(matches_buf)


def load_scraped_parquet_into_duckdb(parquet_dir: Path, duckdb_path: str) -> None:
    """Load all scraped daily Parquet partitions into DuckDB (replacing demo rows).

    Strictly reads from ``region=*/date=*/*.parquet`` and never touches
    ``data/parquet/demo/``. Refuses to modify or wipe DuckDB if no live
    Parquet partitions are found.
    """
    from app.storage.repository import DuckDBRepository
    from app.storage.schema import TABLE_NAMES

    table_files: dict[str, list[Path]] = {
        table: sorted(parquet_dir.glob(f"region=*/date=*/{table}.parquet"))
        for table in TABLE_NAMES
    }
    total_files = sum(len(files) for files in table_files.values())
    if total_files == 0 or not table_files.get("matches"):
        logger.warning(
            "Refusing to overwrite DuckDB (%s): found 0 live matches parquet files "
            "(%d total partition files) under %s/region=*/date=*/ (demo directory is ignored).",
            duckdb_path,
            total_files,
            parquet_dir,
        )
        return

    repo = DuckDBRepository(duckdb_path)
    live_match_count = 0
    tables_loaded = 0
    for table in TABLE_NAMES:
        files = table_files[table]
        if not files:
            logger.warning("No scraped parquet files found for %s", table)
            continue
        dfs = [pd.read_parquet(f) for f in files]
        combined = pd.concat(dfs, ignore_index=True)
        if table == "matches":
            combined = combined.drop_duplicates(subset=["match_id"])
            live_match_count = len(combined)
        repo.replace_table(table, combined)
        tables_loaded += 1
        logger.info("Loaded %d live rows into DuckDB table %s from %d partition file(s)", len(combined), table, len(files))

    logger.info(
        "DuckDB replacement complete (%s): %d live matches replaced DB across %d/%d tables "
        "from %s/region=*/date=*/ (data/parquet/demo/ ignored).",
        duckdb_path,
        live_match_count,
        tables_loaded,
        len(TABLE_NAMES),
        parquet_dir,
    )


def load_scraped_parquet_into_bigquery(
    parquet_dir: Path,
    project_id: str,
    dataset: str,
    gcs_bucket: str = "",
    cleanup_local: bool = False,
) -> None:
    """Upload daily live Parquet partitions to GCS (optional) and append to BigQuery (never reads demo/)."""
    from google.cloud import bigquery, storage
    from app.storage.schema import TABLE_NAMES

    bq = bigquery.Client(project=project_id)
    gcs_client = storage.Client(project=project_id) if gcs_bucket else None
    bucket = gcs_client.bucket(gcs_bucket) if (gcs_client and gcs_bucket) else None

    match_files = sorted(parquet_dir.glob("region=*/date=*/matches.parquet"))
    if not match_files:
        logger.warning("No live matches.parquet found under %s/region=*/date=*/; skipping BigQuery load.", parquet_dir)
        return

    batch_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    uploaded_files: list[Path] = []
    for table in TABLE_NAMES:
        files = sorted(parquet_dir.glob(f"region=*/date=*/{table}.parquet"))
        if not files:
            continue
        if bucket:
            for f in files:
                rel_parent = f.parent.relative_to(parquet_dir).as_posix()
                blob_name = f"parquet/{rel_parent}/{f.stem}_{batch_id}{f.suffix}" if cleanup_local else f"parquet/{f.relative_to(parquet_dir).as_posix()}"
                blob = bucket.blob(blob_name)
                blob.upload_from_filename(str(f))

        dfs = [pd.read_parquet(f) for f in files]
        combined = pd.concat(dfs, ignore_index=True)
        if table == "matches":
            combined = combined.drop_duplicates(subset=["match_id"])

        table_id = f"{project_id}.{dataset}.{table}"
        job_config = bigquery.LoadJobConfig(write_disposition=bigquery.WriteDisposition.WRITE_APPEND)
        job = bq.load_table_from_dataframe(combined, table_id, job_config=job_config)
        job.result()
        logger.info("Appended %d live rows into BigQuery %s", len(combined), table_id)
        uploaded_files.extend(files)

    if cleanup_local and uploaded_files:
        removed = 0
        for f in uploaded_files:
            try:
                f.unlink(missing_ok=True)
                removed += 1
            except OSError as exc:
                logger.warning("Failed to remove local parquet %s: %s", f, exc)
        # Prune empty date=* and region=* directories
        for d in sorted(parquet_dir.glob("region=*/date=*"), reverse=True):
            try:
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
            except OSError:
                pass
        for d in sorted(parquet_dir.glob("region=*"), reverse=True):
            try:
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
            except OSError:
                pass
        logger.info("Cleaned up %d uploaded local parquet file(s) from %s", removed, parquet_dir)


async def _run_scrape_cycle(
    args: argparse.Namespace,
    settings: Any,
    regions: list[str],
    existing_match_ids: set[str] | None,
) -> int:
    client = RiotAPIClient(settings.riot_api_key)
    try:
        counts = await asyncio.gather(
            *[
                scrape_region(
                    client,
                    r,
                    args.seeds_per_region,
                    args.days,
                    args.max_matches_per_region,
                    settings.resolved_parquet_dir,
                    existing_match_ids=existing_match_ids,
                )
                for r in regions
            ]
        )
    finally:
        await client.close()

    total_new = sum(counts)
    logger.info("Scrape cycle complete: %d total new matches across %s", total_new, ",".join(regions))

    if args.load_duckdb:
        load_scraped_parquet_into_duckdb(settings.resolved_parquet_dir, str(settings.resolved_duckdb_path))
    if args.load_bigquery and total_new > 0:
        load_scraped_parquet_into_bigquery(
            settings.resolved_parquet_dir,
            settings.gcp_project_id,
            settings.bq_dataset,
            settings.gcs_bucket,
            cleanup_local=args.cleanup_local,
        )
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
    parser.add_argument("--load-duckdb", action="store_true", help="Load scraped Parquet partitions into DuckDB")
    parser.add_argument("--load-bigquery", action="store_true", help="Upload scraped Parquet to GCS and append to BigQuery")
    parser.add_argument("--cleanup-local", action="store_true", help="Delete uploaded local Parquet files after BigQuery load succeeds")
    parser.add_argument("--loop-sleep-sec", type=int, default=0, help="If >0, run continuously sleeping this many seconds between cycles")
    parser.add_argument("--train", action="store_true", help="Run WPA & scaling training pipeline after loading")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    if not settings.riot_api_key:
        raise SystemExit("RIOT_API_KEY is required to run the live scraper. Use seed_demo for local dev.")

    await ddragon.refresh()
    regions = [r.strip() for r in args.regions.split(",") if r.strip()]
    existing_match_ids: set[str] | None = None
    if args.load_bigquery and settings.gcp_project_id and settings.bq_dataset:
        existing_match_ids = fetch_existing_bq_match_ids(
            settings.gcp_project_id,
            settings.bq_dataset,
            days_back=max(14, args.days + 7),
        )

    if args.loop_sleep_sec and args.loop_sleep_sec > 0:
        cycle = 0
        while True:
            cycle += 1
            logger.info("=== Starting continuous scrape cycle #%d ===", cycle)
            try:
                await _run_scrape_cycle(args, settings, regions, existing_match_ids)
            except Exception:
                logger.exception("Scrape cycle #%d failed; will retry after sleep", cycle)
            logger.info("Sleeping %ds before next scrape cycle", args.loop_sleep_sec)
            await asyncio.sleep(args.loop_sleep_sec)
    else:
        await _run_scrape_cycle(args, settings, regions, existing_match_ids)


if __name__ == "__main__":
    asyncio.run(main())
