"""REST API routes for League Meta Lab."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any, cast

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.analytics.interactions import (
    _base_champ_stats,
    _from_odds,
    _odds,
    compute_blindability_details,
    compute_regularized_pairs,
    compute_role_spread_matrix,
    format_champion_pairs,
    format_offlane_counters_by_role,
)
from app.analytics.mastery import compute_all_mastery_deltas_from_summary, compute_mastery_curve
from app.analytics.scaling import compute_all_scaling_archetypes, compute_scaling_curve_from_aggs
from app.analytics.spectral import compute_spectral_topology, recommend_draft_picks
from app.analytics.wpa import aggregate_item_slots, aggregate_item_slots_conditioned, aggregate_rune_wpa
from app.api.auth import require_auth
from app.cache import (
    champion_detail_cache,
    champion_items_cache,
    get_inflight_lock,
    matchup_detail_cache,
    meta_cache,
    metadata_cache,
    pair_bundle_cache,
    read_gcs_snapshot,
    spectral_cache,
    write_gcs_snapshot_async,
)
from app.ddragon import ddragon
from app.storage.repository import TIER_ORDER, QueryFilters, get_repository

router = APIRouter(prefix="/api/v1", tags=["analytics"], dependencies=[Depends(require_auth)])


def _filters(
    start_date: str | None = None,
    end_date: str | None = None,
    tier: str | None = "ALL",
    region: str | None = "ALL",
    role: str | None = "ALL",
) -> QueryFilters:
    return QueryFilters(
        start_date=start_date or None,
        end_date=end_date or None,
        tier=tier or "ALL",
        region=region or "ALL",
        role=role or "ALL",
    )


def _cache_key(
    start_date: str | None = None,
    end_date: str | None = None,
    tier: str | None = "ALL",
    region: str | None = "ALL",
    role: str | None = "ALL",
) -> tuple[str, str, str, str, str]:
    return (
        start_date or "",
        end_date or "",
        (tier or "ALL").upper(),
        (region or "ALL").lower(),
        (role or "ALL").upper(),
    )


def _query_filters_dep(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    tier: str | None = Query("ALL"),
    region: str | None = Query("ALL"),
    role: str | None = Query("ALL"),
) -> QueryFilters:
    return _filters(start_date, end_date, tier, region, role)


FilterDep = Annotated[QueryFilters, Depends(_query_filters_dep)]


def _get_pair_bundle(
    repo: Any,
    start_date: str | None,
    end_date: str | None,
    tier: str | None,
    region: str | None,
) -> dict[str, Any]:
    key = _cache_key(start_date, end_date, tier, region, "ALL")
    cached = pair_bundle_cache.get(key)
    if cached is not None:
        return cast(dict[str, Any], cached)
    with get_inflight_lock(("bundle", key)):
        cached = pair_bundle_cache.get(key)
        if cached is not None:
            return cast(dict[str, Any], cached)
        f_all = _filters(start_date, end_date, tier, region, "ALL")
        with ThreadPoolExecutor(max_workers=5) as pool:
            f_parts = pool.submit(repo.fetch_participant_summary, f_all)
            f_count = pool.submit(repo.fetch_match_count, f_all)
            f_pairs = pool.submit(repo.fetch_pair_stats, f_all, None, None, 5)
            f_scaling = pool.submit(repo.fetch_scaling_summary, f_all)
            f_mastery = pool.submit(repo.fetch_mastery_summary, f_all)
            parts_summary = f_parts.result()
            match_count = f_count.result()
            pair_all = f_pairs.result()
            scaling_summary = f_scaling.result()
            mastery_summary = f_mastery.result()
        synergy_df = compute_regularized_pairs(pair_all, parts_summary, "synergy", min_games=5)
        counters_all = compute_regularized_pairs(pair_all, parts_summary, "counter", min_games=5, same_role_only=False)
        cached_mat = counters_all.attrs.get("role_spread_matrix")
        role_spread_matrix = cached_mat if isinstance(cached_mat, dict) else compute_role_spread_matrix(counters_all)
        blind_details = compute_blindability_details(counters_all, role_spread_matrix=role_spread_matrix)
        blind_map = {k: v["blindability"] for k, v in blind_details.items()}
        topo = compute_spectral_topology(synergy_df, counters_all, parts_summary, blind_map)
        bundle = {
            "parts_summary": parts_summary,
            "total_matches": match_count,
            "pair_all": pair_all,
            "scaling_summary": scaling_summary,
            "mastery_summary": mastery_summary,
            "synergy_df": synergy_df,
            "counters_all": counters_all,
            "role_spread_matrix": role_spread_matrix,
            "blind_details": blind_details,
            "blind_map": blind_map,
            "topo": topo,
        }
        pair_bundle_cache.set(key, bundle)
        return bundle


def _parse_selected_items(selected: str | None) -> dict[int, int]:
    """Parse comma-separated 'slot:item_id' tokens into {slot: item_id}, ignoring malformed tokens."""
    parsed: dict[int, int] = {}
    if not selected:
        return parsed
    for token in selected.split(","):
        token = token.strip()
        if not token or ":" not in token:
            continue
        parts = token.split(":", 1)
        try:
            slot_idx = int(parts[0].strip())
            item_id = int(parts[1].strip())
        except ValueError:
            continue
        if slot_idx < 0 or slot_idx > 6 or item_id <= 0:
            continue
        parsed[slot_idx] = item_id
    return parsed


def _normalize_context(context: str | None) -> str:
    ctx = (context or "all").lower()
    return ctx if ctx in ("all", "ahead", "behind") else "all"


def _get_champion_items(repo: Any, champion_id: int, f: QueryFilters, context: str) -> Any:
    ctx = _normalize_context(context)
    base_key = (champion_id, *_cache_key(f.start_date, f.end_date, f.tier, f.region, f.role))
    key = (*base_key, ctx)
    cached = champion_items_cache.get(key)
    if cached is not None:
        return cached
    if ctx in ("ahead", "behind"):
        all_cached = champion_items_cache.get((*base_key, "all"))
        if all_cached is not None and "game_state_context" in all_cached.columns:
            filtered = all_cached[all_cached["game_state_context"] == ctx]
            champion_items_cache.set(key, filtered)
            return filtered
    with get_inflight_lock(("items", key)):
        cached = champion_items_cache.get(key)
        if cached is not None:
            return cached
        items_champ = repo.fetch_item_events(f, champion_id=champion_id, context=ctx)
        champion_items_cache.set(key, items_champ)
        return items_champ


def _build_role_distribution(parts_summary: Any, champion_id: int) -> list[dict[str, Any]]:
    role_df = parts_summary[parts_summary["champion_id"] == champion_id]
    if role_df.empty:
        return []
    total_games = int(role_df["games"].sum())
    return [
        {
            "role": str(r["role"]).upper(),
            "games": int(r["games"]),
            "pick_share": round(int(r["games"]) / max(1, total_games) * 100.0, 1),
            "win_rate": round(float(r["wins"]) / max(1, int(r["games"])) * 100.0, 2),
        }
        for _, r in role_df.sort_values("games", ascending=False).iterrows()
        if int(r["games"]) > 0
    ]


def _refresh_metadata_fresh() -> dict[str, Any]:
    repo = get_repository()
    bounds = repo.get_date_bounds()
    result: dict[str, Any] = {
        **bounds,
        "ddragon_version": ddragon.version,
        "tiers": ["ALL", "IRON-SILVER", "GOLD-PLATINUM", "GOLD+", "PLATINUM+", "EMERALD+", "DIAMOND+"],
        "roles": ["ALL", "TOP", "JUNGLE", "MID", "BOT", "SUPPORT"],
        "contexts": [
            {"id": "all", "label": "All"},
            {"id": "ahead", "label": "Ahead"},
            {"id": "behind", "label": "Behind"},
        ],
    }
    metadata_cache.set("meta", result)
    write_gcs_snapshot_async("filters_metadata.json", result)
    return result


@router.get("/filters/metadata")
def filters_metadata() -> dict[str, Any]:
    cached = metadata_cache.get("meta")
    if cached is not None:
        return cast(dict[str, Any], cached)
    snap, age = read_gcs_snapshot("filters_metadata.json")
    if snap is not None and age < 7200.0:
        metadata_cache.set("meta", snap)
        if age > 900.0:
            threading.Thread(target=_refresh_metadata_fresh, daemon=True).start()
        return snap
    return _refresh_metadata_fresh()


def _primary_role_stats(
    parts_all_summary: Any, parts_df: Any
) -> tuple[dict[int, str], dict[int, int], dict[int, int]]:
    champ_totals_df = parts_all_summary.groupby("champion_id", as_index=False).agg(games=("games", "sum"))
    champ_total_games = {int(r["champion_id"]): int(r["games"]) for _, r in champ_totals_df.iterrows()}
    role_counts = (
        parts_df.groupby(["champion_id", "role"], as_index=False)
        .agg(games=("games", "sum"))
        .sort_values("games", ascending=False)
        .drop_duplicates("champion_id")
    )
    primary_role = {int(r["champion_id"]): str(r["role"]) for _, r in role_counts.iterrows()}
    primary_role_games = {int(r["champion_id"]): int(r["games"]) for _, r in role_counts.iterrows()}
    return primary_role, primary_role_games, champ_total_games


def _is_default_meta(
    start_date: str | None, end_date: str | None, tier: str | None, region: str | None, role: str | None
) -> bool:
    return (
        not start_date
        and not end_date
        and (tier or "ALL").upper() == "ALL"
        and (region or "ALL").upper() == "ALL"
        and (role or "ALL").upper() == "ALL"
    )


@router.get("/meta")
def meta_overview(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    tier: str | None = Query("ALL"),
    region: str | None = Query("ALL"),
    role: str | None = Query("ALL"),
) -> dict[str, Any]:
    mkey = _cache_key(start_date, end_date, tier, region, role)
    cached_meta = meta_cache.get(mkey)
    if cached_meta is not None:
        return cast(dict[str, Any], cached_meta)
    is_default = _is_default_meta(start_date, end_date, tier, region, role)
    if is_default:
        snap, age = read_gcs_snapshot("meta_default.json")
        if snap is not None and age < 3600.0:
            meta_cache.set(mkey, snap)
            if age > 1200.0:
                threading.Thread(
                    target=_compute_meta_overview,
                    args=(start_date, end_date, tier, region, role, mkey, True),
                    daemon=True,
                ).start()
            return snap
    return _compute_meta_overview(start_date, end_date, tier, region, role, mkey, is_default)


def _resolve_blind_for_role(blind_details: dict[int, dict[str, Any]], cid: int, role_filter: str) -> dict[str, Any]:
    empty: dict[str, Any] = {"blindability": None, "counter_risk_pct": None, "true_spread_pct": None, "role_spreads": {}}
    entry = blind_details.get(cid)
    if not entry:
        return empty
    if role_filter == "ALL":
        return entry
    return dict(entry.get("by_role", {}).get(role_filter, empty))


def _compute_meta_overview(
    start_date: str | None,
    end_date: str | None,
    tier: str | None,
    region: str | None,
    role: str | None,
    mkey: tuple[str, str, str, str, str],
    save_snapshot: bool,
) -> dict[str, Any]:
    repo = get_repository()
    f = _filters(start_date, end_date, tier, region, role)
    bundle = _get_pair_bundle(repo, start_date, end_date, tier, region)
    parts_all_summary = bundle["parts_summary"]
    if parts_all_summary.empty:
        return {"champions": [], "total_matches_sampled": 0}

    role_filter = (f.role or "ALL").upper()
    if role_filter == "ALL":
        parts_df = parts_all_summary
        scaling_summary = bundle["scaling_summary"]
        mastery_summary = bundle["mastery_summary"]
    else:
        parts_df = parts_all_summary[parts_all_summary["role"].str.upper() == role_filter]
        sc_all = bundle["scaling_summary"]
        scaling_summary = sc_all[sc_all["role"].str.upper() == role_filter] if not sc_all.empty and "role" in sc_all.columns else sc_all
        ms_all = bundle["mastery_summary"]
        mastery_summary = ms_all[ms_all["role"].str.upper() == role_filter] if not ms_all.empty and "role" in ms_all.columns else ms_all
    if parts_df.empty:
        return {"champions": [], "total_matches_sampled": 0}

    blind_details = bundle["blind_details"]
    topo = bundle["topo"]
    node_map = {n["champion_id"]: n for n in topo.get("nodes", [])}

    scaling_map = compute_all_scaling_archetypes(scaling_summary)
    mastery_map = compute_all_mastery_deltas_from_summary(mastery_summary)

    total_picks = float(parts_df["games"].sum())
    effective_matches = max(1.0, total_picks / (10.0 if role_filter == "ALL" else 2.0))
    approx_matches = int(bundle["total_matches"])

    work = parts_df.copy()
    work["_kw"] = work["kills"].astype(float) * work["games"].astype(float)
    work["_dw"] = work["deaths"].astype(float) * work["games"].astype(float)
    work["_aw"] = work["assists"].astype(float) * work["games"].astype(float)
    grouped = work.groupby("champion_id", as_index=False).agg(
        games=("games", "sum"),
        wins=("wins", "sum"),
        kw=("_kw", "sum"),
        dw=("_dw", "sum"),
        aw=("_aw", "sum"),
    )
    grouped["kills"] = grouped["kw"] / grouped["games"].clip(lower=1)
    grouped["deaths"] = grouped["dw"] / grouped["games"].clip(lower=1)
    grouped["assists"] = grouped["aw"] / grouped["games"].clip(lower=1)
    primary_role, primary_role_games, champ_total_games = _primary_role_stats(parts_all_summary, parts_df)

    champs_out: list[dict[str, Any]] = []
    for _, r in grouped.iterrows():
        cid = int(r["champion_id"])
        meta = ddragon.get_champion(cid)
        n_games = int(r["games"])
        role_share = round(primary_role_games.get(cid, n_games) / max(1, champ_total_games.get(cid, n_games)) * 100.0, 2)
        wr = float(r["wins"]) / max(1, n_games) * 100.0
        pick_rate = (n_games / effective_matches) * 100.0
        sc = scaling_map.get(cid, {"archetype": "Flat", "slope": 0.0, "sparkline": []})
        bd = _resolve_blind_for_role(blind_details, cid, role_filter)
        node = node_map.get(cid, {})
        champs_out.append({
            "champion_id": cid,
            "name": meta["name"],
            "icon_url": meta["icon_url"],
            "role": primary_role.get(cid, "MID"),
            "role_share": role_share,
            "games": n_games,
            "win_rate": round(wr, 2),
            "pick_rate": round(pick_rate, 2),
            "kda": round((float(r["kills"]) + float(r["assists"])) / max(1.0, float(r["deaths"])), 2),
            "blindability": bd["blindability"],
            "counter_risk_pct": bd["counter_risk_pct"],
            "true_spread_pct": bd["true_spread_pct"],
            "centrality": node.get("centrality", 50.0),
            "cluster_name": node.get("cluster_name", "Generalist"),
            "scaling_archetype": sc["archetype"],
            "scaling_slope": sc["slope"],
            "scaling_sparkline": sc.get("sparkline", []),
            "mastery_delta": mastery_map.get(cid),
        })

    champs_out.sort(key=lambda x: x["win_rate"], reverse=True)
    result = {
        "champions": champs_out,
        "total_matches_sampled": approx_matches,
    }
    meta_cache.set(mkey, result)
    if save_snapshot:
        write_gcs_snapshot_async("meta_default.json", result)
    return result


@router.get("/champions/{champion_id}/items")
def champion_items_conditioned(
    champion_id: int,
    f: FilterDep,
    context: str = Query("all"),
    selected: str | None = Query(None),
    min_games: int = Query(15, ge=1, le=500),
) -> dict[str, Any]:
    repo = get_repository()
    parsed_selected = _parse_selected_items(selected)
    items_champ = _get_champion_items(repo, champion_id, f, context)
    slots, conditioned_matches = aggregate_item_slots_conditioned(
        items_champ,
        selected=parsed_selected or None,
        min_games=min_games,
        min_pick_share=0.025,
    )
    return {
        "champion_id": champion_id,
        "context": context,
        "selected": parsed_selected,
        "conditioned_matches": conditioned_matches,
        "item_slots": slots,
    }


@router.get("/champions/{champion_id}")
def champion_detail(
    champion_id: int,
    f: FilterDep,
    context: str = Query("all"),
    min_games: int = Query(15, ge=1, le=500),
) -> dict[str, Any]:
    ctx = _normalize_context(context)
    dkey = (champion_id, *_cache_key(f.start_date, f.end_date, f.tier, f.region, f.role), ctx, min_games)
    cached_detail = champion_detail_cache.get(dkey)
    if cached_detail is not None:
        return cast(dict[str, Any], cached_detail)

    with get_inflight_lock(("champ", dkey)):
        cached_detail = champion_detail_cache.get(dkey)
        if cached_detail is not None:
            return cast(dict[str, Any], cached_detail)
        return _compute_champion_detail(champion_id, f, ctx, min_games, dkey)


def _compute_champion_detail(
    champion_id: int,
    f: QueryFilters,
    ctx: str,
    min_games: int,
    dkey: tuple[Any, ...],
) -> dict[str, Any]:
    repo = get_repository()
    with ThreadPoolExecutor(max_workers=6) as pool:
        f_bundle = pool.submit(_get_pair_bundle, repo, f.start_date, f.end_date, f.tier, f.region)
        f_parts = pool.submit(repo.fetch_participants, f, champion_id)
        f_items = pool.submit(_get_champion_items, repo, champion_id, f, ctx)
        f_sc_min = pool.submit(repo.fetch_scaling_minute_agg, f, champion_id)
        f_sc_lvl = pool.submit(repo.fetch_scaling_level_agg, f, champion_id)
        f_dur = pool.submit(repo.fetch_match_duration_agg, f, champion_id)
        bundle = f_bundle.result()
        parts_champ = f_parts.result()
        items_champ = f_items.result()
        min_agg = f_sc_min.result()
        lvl_agg = f_sc_lvl.result()
        dur_agg = f_dur.result()

    parts_summary = bundle["parts_summary"]
    if parts_summary.empty or parts_champ.empty:
        raise HTTPException(status_code=404, detail="No data found for champion with current filters")

    role_distribution = _build_role_distribution(parts_summary, champion_id)
    role_filter = (f.role or "ALL").upper()
    synergy_df = bundle["synergy_df"]
    counters_all = bundle["counters_all"]
    bd = _resolve_blind_for_role(bundle["blind_details"], champion_id, role_filter)

    topo = bundle["topo"]
    node: dict[str, Any] = next((n for n in topo.get("nodes", []) if n["champion_id"] == champion_id), {})

    best_synergies, _ = format_champion_pairs(synergy_df, champion_id, limit=8)
    best_vs, worst_vs = format_champion_pairs(counters_all, champion_id, limit=8, same_role_only=True)

    item_slots = aggregate_item_slots(items_champ, min_games=min_games, min_pick_share=0.025)
    runes = aggregate_rune_wpa(parts_champ, min_games=max(5, min_games // 2))
    scaling = compute_scaling_curve_from_aggs(min_agg, lvl_agg, dur_agg)
    mastery = compute_mastery_curve(parts_champ)

    meta = ddragon.get_champion(champion_id)
    n_games = int(len(parts_champ))
    wr = round(float(parts_champ["win"].astype(float).mean()) * 100.0, 2)
    denom_df = (
        parts_summary
        if role_filter == "ALL"
        else parts_summary[parts_summary["role"].str.upper() == role_filter]
    )
    divisor = 10.0 if role_filter == "ALL" else 2.0
    pick_rate = round(n_games / max(1.0, float(denom_df["games"].sum()) / divisor) * 100.0, 2)
    primary_role = str(parts_champ["role"].mode().iloc[0]) if not parts_champ.empty else "MID"
    effective_role = role_filter if role_filter != "ALL" else primary_role.upper()
    offlane_counters = format_offlane_counters_by_role(counters_all, champion_id, effective_role)

    result: dict[str, Any] = {
        "champion": {
            **meta,
            "role": primary_role,
            "games": n_games,
            "win_rate": wr,
            "pick_rate": pick_rate,
            "kda": round(
                (float(parts_champ["kills"].mean()) + float(parts_champ["assists"].mean()))
                / max(1.0, float(parts_champ["deaths"].mean())),
                2,
            ),
            "blindability": bd["blindability"],
            "counter_risk_pct": bd["counter_risk_pct"],
            "true_spread_pct": bd["true_spread_pct"],
            "role_spreads": bd.get("role_spreads", {}),
            "centrality": node.get("centrality", 50.0),
            "cluster_name": node.get("cluster_name", "Generalist"),
            "fiedler": node.get("fiedler", 0.0),
            "mastery_delta": mastery["mastery_delta"],
            "scaling_archetype": scaling["archetype"],
        },
        "role_distribution": role_distribution,
        "context": ctx,
        "item_slots": item_slots,
        "runes": runes,
        "scaling": scaling,
        "mastery": mastery,
        "synergies": best_synergies,
        "counters_strong": best_vs,
        "counters_weak": worst_vs,
        "offlane_counters": offlane_counters,
    }
    champion_detail_cache.set(dkey, result)
    return result


def _summarize_matchup_pair(  # noqa: PLR0913 - direct summary lookup across pair and role filters
    bundle: dict[str, Any],
    champ_a: int,
    champ_b: int,
    ra: str,
    rb: str,
) -> dict[str, Any]:
    counters_all = bundle["counters_all"]
    mask = (counters_all["champ_a"] == champ_a) & (counters_all["champ_b"] == champ_b)
    if ra != "ALL" and "role_a" in counters_all.columns:
        mask &= counters_all["role_a"].str.upper() == ra
    if rb != "ALL" and "role_b" in counters_all.columns:
        mask &= counters_all["role_b"].str.upper() == rb
    row = counters_all[mask]
    if not row.empty:
        games_s = row["games"].astype(float)
        total_games = int(games_s.sum())
        total_wins = int(row["wins"].sum())
        raw_wr = total_wins / max(1, total_games)
        exp_wr = float((row["expected_wr"].astype(float) * games_s).sum() / max(1.0, float(games_s.sum())))
        shrunk_delta = float((row["shrunk_delta"].astype(float) * games_s).sum() / max(1.0, float(games_s.sum())))
        return {
            "games": total_games,
            "win_rate": round(raw_wr * 100.0, 2),
            "expected_wr": round(exp_wr * 100.0, 2),
            "raw_delta": round((raw_wr - exp_wr) * 100.0, 2),
            "shrunk_delta": round(shrunk_delta * 100.0, 2),
        }

    pair_all = bundle["pair_all"]
    if pair_all.empty:
        return {"games": 0, "win_rate": 50.0, "expected_wr": 50.0, "raw_delta": 0.0, "shrunk_delta": 0.0}
    sub = pair_all[
        (pair_all["relation"] == "counter")
        & (pair_all["champ_a"] == champ_a)
        & (pair_all["champ_b"] == champ_b)
    ]
    if ra != "ALL" and "role_a" in sub.columns:
        sub = sub[sub["role_a"].str.upper() == ra]
    if rb != "ALL" and "role_b" in sub.columns:
        sub = sub[sub["role_b"].str.upper() == rb]
    if sub.empty:
        return {"games": 0, "win_rate": 50.0, "expected_wr": 50.0, "raw_delta": 0.0, "shrunk_delta": 0.0}
    role_wr, champ_wr, _, _, global_wr = _base_champ_stats(bundle["parts_summary"])
    role_matrix = bundle["role_spread_matrix"]
    p_a = np.array([role_wr.get((int(c), str(r).upper()), champ_wr.get(int(c), global_wr)) for c, r in zip(sub["champ_a"], sub["role_a"], strict=False)], dtype=float)
    p_b = np.array([role_wr.get((int(c), str(r).upper()), champ_wr.get(int(c), global_wr)) for c, r in zip(sub["champ_b"], sub["role_b"], strict=False)], dtype=float)
    exp_arr = _from_odds(_odds(p_a) / _odds(p_b))
    games_f = sub["games"].astype(float).to_numpy()
    wins_f = sub["wins"].astype(float).to_numpy()
    raw_delta_arr = (wins_f / np.maximum(games_f, 1.0)) - exp_arr
    eff_prior = np.array([float(np.clip(0.25 / max(role_matrix.get((str(r1).upper(), str(r2).upper()), 0.008), 0.002) ** 2, 100.0, 5000.0)) for r1, r2 in zip(sub["role_a"], sub["role_b"], strict=False)], dtype=float)
    shrunk_arr = (games_f / (games_f + eff_prior)) * raw_delta_arr
    total_games = int(games_f.sum())
    raw_wr = float(wins_f.sum()) / max(1, total_games)
    exp_wr = float((exp_arr * games_f).sum() / max(1.0, float(games_f.sum())))
    shrunk_delta = float((shrunk_arr * games_f).sum() / max(1.0, float(games_f.sum())))
    return {
        "games": total_games,
        "win_rate": round(raw_wr * 100.0, 2),
        "expected_wr": round(exp_wr * 100.0, 2),
        "raw_delta": round((raw_wr - exp_wr) * 100.0, 2),
        "shrunk_delta": round(shrunk_delta * 100.0, 2),
    }


@router.get("/matchups/{champ_a}/{champ_b}")
def matchup_detail(  # noqa: PLR0913 - FastAPI query parameters
    champ_a: int,
    champ_b: int,
    *,
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    tier: str | None = Query("ALL"),
    region: str | None = Query("ALL"),
    role_a: str | None = Query(None),
    role_b: str | None = Query(None),
) -> dict[str, Any]:
    ra = (role_a or "ALL").upper()
    rb = (role_b or "ALL").upper()
    mkey = (champ_a, champ_b, *_cache_key(start_date, end_date, tier, region, "ALL"), ra, rb)
    cached_matchup = matchup_detail_cache.get(mkey)
    if cached_matchup is not None:
        return cast(dict[str, Any], cached_matchup)
    with get_inflight_lock(("matchup", mkey)):
        cached_matchup = matchup_detail_cache.get(mkey)
        if cached_matchup is not None:
            return cast(dict[str, Any], cached_matchup)
        repo = get_repository()
        f = _filters(start_date, end_date, tier, region, "ALL")
        fa = _filters(start_date, end_date, tier, region, ra)
        fb = _filters(start_date, end_date, tier, region, rb)

        with ThreadPoolExecutor(max_workers=5) as pool:
            f_bundle = pool.submit(_get_pair_bundle, repo, start_date, end_date, tier, region)
            f_sca_m = pool.submit(repo.fetch_scaling_minute_agg, fa, champ_a)
            f_scb_m = pool.submit(repo.fetch_scaling_minute_agg, fb, champ_b)
            f_items = pool.submit(repo.fetch_matchup_item_events, f, champ_a, champ_b, role_a=ra, role_b=rb)
            f_tier = pool.submit(repo.fetch_matchup_tier_breakdown, f, champ_a, champ_b, role_a=ra, role_b=rb)
            bundle = f_bundle.result()
            sca_m = f_sca_m.result()
            scb_m = f_scb_m.result()
            matchup_items = f_items.result()
            tier_df = f_tier.result()

        summary = _summarize_matchup_pair(bundle, champ_a, champ_b, ra, rb)
        scaling_a = compute_scaling_curve_from_aggs(sca_m)
        scaling_b = compute_scaling_curve_from_aggs(scb_m)
        item_slots = aggregate_item_slots(matchup_items, min_games=3, min_pick_share=0.05)

        tier_rows: list[dict[str, Any]] = []
        if not tier_df.empty:
            tier_map = {str(r["avg_tier"]): r for _, r in tier_df.iterrows()}
            for t in TIER_ORDER:
                if t in tier_map:
                    tr = tier_map[t]
                    n = int(tr["games"])
                    tier_rows.append({
                        "tier": t,
                        "games": n,
                        "win_rate": round(float(tr["wins"]) / max(1, n) * 100.0, 2),
                    })

        result = {
            "champ_a": ddragon.get_champion(champ_a),
            "champ_b": ddragon.get_champion(champ_b),
            "summary": summary,
            "scaling_a": scaling_a,
            "scaling_b": scaling_b,
            "item_slots": item_slots,
            "tier_breakdown": tier_rows,
        }
        matchup_detail_cache.set(mkey, result)
        return result


@router.get("/spectral")
def spectral_explorer(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    tier: str | None = Query("ALL"),
    region: str | None = Query("ALL"),
) -> dict[str, Any]:
    skey = _cache_key(start_date, end_date, tier, region, "ALL")
    cached_spec = spectral_cache.get(skey)
    if cached_spec is not None:
        return cast(dict[str, Any], cached_spec)
    repo = get_repository()
    bundle = _get_pair_bundle(repo, start_date, end_date, tier, region)
    topo = cast(dict[str, Any], bundle["topo"])
    spectral_cache.set(skey, topo)
    return topo


class DraftRecommendRequest(BaseModel):
    allies: list[int] = []
    enemies: list[int] = []
    ally_roles: dict[int, str] = {}
    enemy_roles: dict[int, str] = {}
    target_role: str | None = "ALL"
    start_date: str | None = None
    end_date: str | None = None
    tier: str | None = "ALL"
    region: str | None = "ALL"


@router.post("/draft/recommend")
def draft_recommend(body: DraftRecommendRequest) -> dict[str, Any]:
    repo = get_repository()
    bundle = _get_pair_bundle(repo, body.start_date, body.end_date, body.tier, body.region)
    recs = recommend_draft_picks(
        allies=body.allies,
        enemies=body.enemies,
        target_role=body.target_role,
        topology=bundle["topo"],
        synergy_df=bundle["synergy_df"],
        counters_df=bundle["counters_all"],
        top_n=8,
        ally_roles=body.ally_roles,
        enemy_roles=body.enemy_roles,
        blind_details=bundle["blind_details"],
        role_spread_matrix=bundle["role_spread_matrix"],
    )
    return {"recommendations": recs}
