"""REST API routes for League Meta Lab."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Annotated, Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.analytics.interactions import (
    _base_champ_stats,
    _from_odds,
    _odds,
    compute_blindability_details,
    compute_regularized_pairs,
    compute_role_spread_matrix,
    compute_synergy_team_fit_details,
    format_champion_pairs,
    format_offlane_counters_by_role,
)
from app.analytics.mastery import compute_all_mastery_deltas_from_summary, compute_mastery_curve_from_summary
from app.analytics.scaling import compute_all_scaling_archetypes, compute_scaling_curve_from_aggs
from app.analytics.spectral import compute_spectral_topology, recommend_draft_picks
from app.analytics.wpa import (
    aggregate_item_slots,
    aggregate_item_slots_conditioned,
    aggregate_item_slots_from_summary,
    aggregate_rune_wpa_from_summary,
)
from app.api.auth import require_auth
from app.cache import (
    PairBundle,
    champion_detail_cache,
    champion_items_cache,
    get_with_gcs_swr,
    matchup_detail_cache,
    meta_cache,
    metadata_cache,
    pair_bundle_cache,
)
from app.ddragon import ddragon
from app.storage.repository import TIER_ORDER, AnalyticsRepository, QueryFilters, get_repository

router = APIRouter(prefix="/api/v1", tags=["analytics"], dependencies=[Depends(require_auth)])


def _query_filters_dep(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    tier: str | None = Query("ALL"),
    region: str | None = Query("ALL"),
    role: str | None = Query("ALL"),
) -> QueryFilters:
    return QueryFilters(
        start_date=start_date or None,
        end_date=end_date or None,
        tier=tier or "ALL",
        region=region or "ALL",
        role=role or "ALL",
    )


FilterDep = Annotated[QueryFilters, Depends(_query_filters_dep)]


def _cache_key(f: QueryFilters, *, ignore_role: bool = False) -> tuple[str, str, str, str, str]:
    return (
        f.start_date or "",
        f.end_date or "",
        (f.tier or "ALL").upper(),
        (f.region or "ALL").lower(),
        "ALL" if ignore_role else (f.role or "ALL").upper(),
    )


def _is_default_filters(f: QueryFilters) -> bool:
    return _cache_key(f) == ("", "", "ALL", "all", "ALL")


def _filter_by_role(df: pd.DataFrame, role_filter: str) -> pd.DataFrame:
    if role_filter == "ALL" or df.empty or "role" not in df.columns:
        return df
    return df[df["role"].str.upper() == role_filter]


def _get_pair_bundle(repo: AnalyticsRepository, f: QueryFilters) -> PairBundle:
    key = _cache_key(f, ignore_role=True)

    def _compute() -> PairBundle:
        f_all = replace(f, role="ALL")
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
        syn_mat = synergy_df.attrs.get("role_spread_matrix")
        team_fit_details = compute_synergy_team_fit_details(
            synergy_df, synergy_role_matrix=syn_mat if isinstance(syn_mat, dict) else None
        )
        blind_map = {k: v["blindability"] for k, v in blind_details.items()}
        topo = compute_spectral_topology(synergy_df, counters_all, parts_summary, blind_map)
        return {
            "parts_summary": parts_summary,
            "total_matches": match_count,
            "pair_all": pair_all,
            "scaling_summary": scaling_summary,
            "mastery_summary": mastery_summary,
            "synergy_df": synergy_df,
            "counters_all": counters_all,
            "role_spread_matrix": role_spread_matrix,
            "blind_details": blind_details,
            "team_fit_details": team_fit_details,
            "topo": topo,
        }

    return pair_bundle_cache.get_or_compute(key, _compute)


def _parse_selected_items(selected: str | None) -> dict[int, int]:
    """Parse comma-separated 'slot:item_id' tokens into {slot: item_id}, ignoring malformed tokens."""
    parsed: dict[int, int] = {}
    for token in (selected or "").split(","):
        if ":" not in token:
            continue
        slot_s, item_s = token.split(":", 1)
        try:
            slot_idx, item_id = int(slot_s.strip()), int(item_s.strip())
        except ValueError:
            continue
        if 0 <= slot_idx <= 6 and item_id > 0:
            parsed[slot_idx] = item_id
    return parsed


def _normalize_context(context: str | None) -> str:
    ctx = (context or "all").lower()
    return ctx if ctx in ("all", "ahead", "behind") else "all"


def _get_champion_item_summary(repo: AnalyticsRepository, champion_id: int, f: QueryFilters) -> pd.DataFrame:
    key = ("summary", champion_id, *_cache_key(f))
    return champion_items_cache.get_or_compute(key, lambda: repo.fetch_item_slot_summary(f, champion_id))


def _get_champion_items(repo: AnalyticsRepository, champion_id: int, f: QueryFilters, context: str) -> pd.DataFrame:
    ctx = _normalize_context(context)
    base_key = ("raw", champion_id, *_cache_key(f))
    key = (*base_key, ctx)
    if ctx in ("ahead", "behind"):
        all_cached = champion_items_cache.get((*base_key, "all"))
        if isinstance(all_cached, pd.DataFrame) and "game_state_context" in all_cached.columns:
            filtered = all_cached[all_cached["game_state_context"] == ctx]
            champion_items_cache.set(key, filtered)
            return filtered
    return champion_items_cache.get_or_compute(key, lambda: repo.fetch_item_events(f, champion_id=champion_id, context=ctx))


def _build_role_distribution(parts_summary: pd.DataFrame, champion_id: int) -> list[dict[str, Any]]:
    role_df = parts_summary[parts_summary["champion_id"] == champion_id]
    if role_df.empty:
        return []
    total_games = max(1, int(role_df["games"].sum()))
    return [
        {
            "role": str(r["role"]).upper(),
            "games": int(r["games"]),
            "pick_share": round(int(r["games"]) / total_games * 100.0, 1),
            "win_rate": round(float(r["wins"]) / max(1, int(r["games"])) * 100.0, 2),
        }
        for _, r in role_df.sort_values("games", ascending=False).iterrows()
        if int(r["games"]) > 0
    ]


def _compute_filters_metadata() -> dict[str, Any]:
    return {
        **get_repository().get_date_bounds(),
        "ddragon_version": ddragon.version,
        "tiers": ["ALL", "IRON-SILVER", "GOLD-PLATINUM", "GOLD+", "PLATINUM+", "EMERALD+", "DIAMOND+"],
        "roles": ["ALL", "TOP", "JUNGLE", "MID", "BOT", "SUPPORT"],
        "contexts": [
            {"id": "all", "label": "All"},
            {"id": "ahead", "label": "Ahead"},
            {"id": "behind", "label": "Behind"},
        ],
    }


@router.get("/filters/metadata")
def filters_metadata() -> dict[str, Any]:
    return get_with_gcs_swr(
        metadata_cache,
        "meta",
        "filters_metadata.json",
        stale_after_sec=900.0,
        compute=_compute_filters_metadata,
    )


def _primary_role_stats(
    parts_all_summary: pd.DataFrame, parts_df: pd.DataFrame
) -> tuple[dict[int, str], dict[int, int], dict[int, int]]:
    champ_total_games = {
        int(cid): int(g)
        for cid, g in parts_all_summary.groupby("champion_id")["games"].sum().items()
    }
    role_counts = (
        parts_df.groupby(["champion_id", "role"], as_index=False)
        .agg(games=("games", "sum"))
        .sort_values("games", ascending=False)
        .drop_duplicates("champion_id")
    )
    primary_role = {int(r["champion_id"]): str(r["role"]) for _, r in role_counts.iterrows()}
    primary_role_games = {int(r["champion_id"]): int(r["games"]) for _, r in role_counts.iterrows()}
    return primary_role, primary_role_games, champ_total_games


def _filter_to_primary_roles(df: pd.DataFrame, primary_role: dict[int, str]) -> pd.DataFrame:
    if df.empty or "champion_id" not in df.columns or "role" not in df.columns:
        return df
    expected = df["champion_id"].astype(int).map(primary_role)
    return df[df["role"].astype(str).str.upper() == expected.fillna("").str.upper()]


def _resolve_blind_for_role(blind_details: dict[int, dict[str, Any]], cid: int, role_filter: str) -> dict[str, Any]:
    empty: dict[str, Any] = {"blindability": None, "counter_risk_pct": None, "true_spread_pct": None, "role_spreads": {}}
    entry = blind_details.get(cid)
    if not entry:
        return empty
    return entry if role_filter == "ALL" else dict(entry.get("by_role", {}).get(role_filter, empty))


def _resolve_team_fit_for_role(
    team_fit_details: dict[int, dict[str, Any]], cid: int, role_filter: str, fallback: float = 50.0
) -> float:
    entry = team_fit_details.get(cid)
    if not entry:
        return fallback
    if role_filter == "ALL":
        return float(entry.get("centrality", fallback))
    return float(entry.get("by_role", {}).get(role_filter, fallback))


def _compute_meta_overview(f: QueryFilters) -> dict[str, Any]:
    bundle = _get_pair_bundle(get_repository(), f)
    parts_all = bundle["parts_summary"]
    if parts_all.empty:
        return {"champions": [], "total_matches_sampled": 0}

    role_filter = (f.role or "ALL").upper()
    primary_role, primary_role_games, champ_total_games = _primary_role_stats(
        parts_all, _filter_by_role(parts_all, role_filter)
    )
    if role_filter == "ALL":
        parts_df = _filter_to_primary_roles(parts_all, primary_role)
        scaling_src = _filter_to_primary_roles(bundle["scaling_summary"], primary_role)
        mastery_src = _filter_to_primary_roles(bundle["mastery_summary"], primary_role)
        effective_matches = max(1.0, float(parts_all["games"].sum()) / 10.0)
    else:
        parts_df = _filter_by_role(parts_all, role_filter)
        scaling_src = _filter_by_role(bundle["scaling_summary"], role_filter)
        mastery_src = _filter_by_role(bundle["mastery_summary"], role_filter)
        effective_matches = max(1.0, float(parts_df["games"].sum()) / 2.0)

    if parts_df.empty:
        return {"champions": [], "total_matches_sampled": 0}

    blind_details = bundle["blind_details"]
    team_fit_details = bundle["team_fit_details"]
    node_map = {n["champion_id"]: n for n in bundle["topo"].get("nodes", [])}
    scaling_map = compute_all_scaling_archetypes(scaling_src)
    mastery_map = compute_all_mastery_deltas_from_summary(mastery_src)

    games_f = parts_df["games"].astype(float)
    work = parts_df.assign(
        _kw=parts_df["kills"].astype(float) * games_f,
        _dw=parts_df["deaths"].astype(float) * games_f,
        _aw=parts_df["assists"].astype(float) * games_f,
    )
    grouped = work.groupby("champion_id", as_index=False).agg(
        games=("games", "sum"), wins=("wins", "sum"), kw=("_kw", "sum"), dw=("_dw", "sum"), aw=("_aw", "sum")
    )

    champs_out: list[dict[str, Any]] = []
    for _, r in grouped.iterrows():
        cid = int(r["champion_id"])
        meta = ddragon.get_champion(cid)
        n_games = int(r["games"])
        denom = max(1, n_games)
        champ_role = primary_role.get(cid, "MID").upper()
        sc = scaling_map.get(cid, {"archetype": "Flat", "slope": 0.0, "sparkline": []})
        bd = _resolve_blind_for_role(blind_details, cid, champ_role)
        node = node_map.get(cid, {})
        champs_out.append({
            "champion_id": cid,
            "name": meta["name"],
            "icon_url": meta["icon_url"],
            "role": champ_role,
            "role_share": round(primary_role_games.get(cid, n_games) / max(1, champ_total_games.get(cid, n_games)) * 100.0, 2),
            "games": n_games,
            "win_rate": round(float(r["wins"]) / denom * 100.0, 2),
            "pick_rate": round((n_games / effective_matches) * 100.0, 2),
            "kda": round((float(r["kw"]) + float(r["aw"])) / max(float(denom), float(r["dw"])), 2),
            "blindability": bd["blindability"],
            "counter_risk_pct": bd["counter_risk_pct"],
            "true_spread_pct": bd["true_spread_pct"],
            "centrality": _resolve_team_fit_for_role(team_fit_details, cid, champ_role, float(node.get("centrality", 50.0))),
            "cluster_name": node.get("cluster_name", "Generalist"),
            "scaling_archetype": sc["archetype"],
            "scaling_slope": sc["slope"],
            "scaling_sparkline": sc.get("sparkline", []),
            "mastery_delta": mastery_map.get(cid),
        })

    champs_out.sort(key=lambda x: x["win_rate"], reverse=True)
    return {"champions": champs_out, "total_matches_sampled": int(bundle["total_matches"])}


@router.get("/meta")
def meta_overview(f: FilterDep) -> dict[str, Any]:
    mkey = _cache_key(f)
    if _is_default_filters(f):
        return get_with_gcs_swr(
            meta_cache,
            mkey,
            "meta_default.json",
            stale_after_sec=1200.0,
            compute=lambda: _compute_meta_overview(f),
        )
    return meta_cache.get_or_compute(mkey, lambda: _compute_meta_overview(f))


@router.get("/champions/{champion_id}/items")
def champion_items_conditioned(
    champion_id: int,
    f: FilterDep,
    context: str = Query("all"),
    selected: str | None = Query(None),
    min_games: int = Query(15, ge=1, le=500),
) -> dict[str, Any]:
    repo = get_repository()
    if (f.role or "").upper() == "PRIMARY":
        bundle = _get_pair_bundle(repo, f)
        f = replace(f, role=_resolve_champion_role_filter(bundle["parts_summary"], champion_id, "PRIMARY"))
    ctx = _normalize_context(context)
    parsed_selected = _parse_selected_items(selected)
    if not parsed_selected:
        summary_df = _get_champion_item_summary(repo, champion_id, f)
        slots = aggregate_item_slots_from_summary(summary_df, context=ctx, min_games=min_games, min_pick_share=0.025)
        cond_matches = max((int(s["total_games"]) for s in slots), default=0)
        return {
            "champion_id": champion_id,
            "context": context,
            "selected": {},
            "conditioned_matches": cond_matches,
            "item_slots": slots,
        }
    items_champ = _get_champion_items(repo, champion_id, f, ctx)
    slots, conditioned_matches = aggregate_item_slots_conditioned(
        items_champ,
        selected=parsed_selected,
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


def _champion_headline_stats(
    parts_summary: pd.DataFrame, champion_id: int, role_filter: str
) -> tuple[int, float, float, float, str]:
    denom_df = _filter_by_role(parts_summary, role_filter)
    champ_rows = denom_df[denom_df["champion_id"] == champion_id]
    if champ_rows.empty:
        raise HTTPException(status_code=404, detail="No data found for champion with current filters")
    games_f = champ_rows["games"].astype(float)
    n_games = int(games_f.sum())
    wins = float(champ_rows["wins"].sum())
    wr = wins / max(1, n_games)
    kw = float((champ_rows["kills"].astype(float) * games_f).sum())
    dw = float((champ_rows["deaths"].astype(float) * games_f).sum())
    aw = float((champ_rows["assists"].astype(float) * games_f).sum())
    kda = round((kw + aw) / max(float(max(1, n_games)), dw), 2)
    divisor = 10.0 if role_filter == "ALL" else 2.0
    pick_rate = round(n_games / max(1.0, float(denom_df["games"].sum()) / divisor) * 100.0, 2)
    top_role_row = champ_rows.sort_values("games", ascending=False).iloc[0]
    return n_games, wr, pick_rate, kda, str(top_role_row["role"])


def _resolve_champion_role_filter(parts_summary: pd.DataFrame, champion_id: int, requested_role: str) -> str:
    role_key = (requested_role or "PRIMARY").upper()
    if role_key != "PRIMARY":
        return role_key
    champ_rows = parts_summary[parts_summary["champion_id"] == champion_id]
    if champ_rows.empty:
        raise HTTPException(status_code=404, detail="No data found for champion with current filters")
    return str(champ_rows.sort_values("games", ascending=False).iloc[0]["role"]).upper()


def _compute_champion_detail(champion_id: int, f: QueryFilters, ctx: str, min_games: int) -> dict[str, Any]:
    repo = get_repository()
    requested = (f.role or "PRIMARY").upper()
    if requested == "PRIMARY":
        bundle = _get_pair_bundle(repo, f)
        parts_summary = bundle["parts_summary"]
        if parts_summary.empty:
            raise HTTPException(status_code=404, detail="No data found for champion with current filters")
        role_filter = _resolve_champion_role_filter(parts_summary, champion_id, requested)
        f_eff = replace(f, role=role_filter)
        with ThreadPoolExecutor(max_workers=5) as pool:
            f_runes = pool.submit(repo.fetch_rune_summary, f_eff, champion_id)
            f_items = pool.submit(_get_champion_item_summary, repo, champion_id, f_eff)
            f_sc_min = pool.submit(repo.fetch_scaling_minute_agg, f_eff, champion_id)
            f_sc_lvl = pool.submit(repo.fetch_scaling_level_agg, f_eff, champion_id)
            f_dur = pool.submit(repo.fetch_match_duration_agg, f_eff, champion_id)
            rune_summary, item_summary = f_runes.result(), f_items.result()
            min_agg, lvl_agg, dur_agg = f_sc_min.result(), f_sc_lvl.result(), f_dur.result()
    else:
        role_filter = requested
        with ThreadPoolExecutor(max_workers=6) as pool:
            f_bundle = pool.submit(_get_pair_bundle, repo, f)
            f_runes = pool.submit(repo.fetch_rune_summary, f, champion_id)
            f_items = pool.submit(_get_champion_item_summary, repo, champion_id, f)
            f_sc_min = pool.submit(repo.fetch_scaling_minute_agg, f, champion_id)
            f_sc_lvl = pool.submit(repo.fetch_scaling_level_agg, f, champion_id)
            f_dur = pool.submit(repo.fetch_match_duration_agg, f, champion_id)
            bundle = f_bundle.result()
            rune_summary, item_summary = f_runes.result(), f_items.result()
            min_agg, lvl_agg, dur_agg = f_sc_min.result(), f_sc_lvl.result(), f_dur.result()
        parts_summary = bundle["parts_summary"]
        if parts_summary.empty:
            raise HTTPException(status_code=404, detail="No data found for champion with current filters")

    n_games, wr, pick_rate, kda, primary_role = _champion_headline_stats(parts_summary, champion_id, role_filter)
    effective_role = role_filter if role_filter != "ALL" else primary_role.upper()
    pair_role = role_filter if role_filter != "ALL" else None
    bd = _resolve_blind_for_role(bundle["blind_details"], champion_id, role_filter)
    node: dict[str, Any] = next((n for n in bundle["topo"].get("nodes", []) if n["champion_id"] == champion_id), {})
    centrality = _resolve_team_fit_for_role(
        bundle["team_fit_details"], champion_id, role_filter, float(node.get("centrality", 50.0))
    )
    best_synergies, worst_synergies = format_champion_pairs(
        bundle["synergy_df"], champion_id, limit=8, my_role=pair_role
    )
    best_vs, worst_vs = format_champion_pairs(
        bundle["counters_all"], champion_id, limit=8, same_role_only=True, my_role=pair_role
    )

    scaling = compute_scaling_curve_from_aggs(min_agg, lvl_agg, dur_agg)
    mastery = compute_mastery_curve_from_summary(_filter_by_role(bundle["mastery_summary"], role_filter), champion_id)

    return {
        "champion": {
            **ddragon.get_champion(champion_id),
            "role": effective_role,
            "active_role": role_filter,
            "games": n_games,
            "win_rate": round(wr * 100.0, 2),
            "pick_rate": pick_rate,
            "kda": kda,
            "blindability": bd["blindability"],
            "counter_risk_pct": bd["counter_risk_pct"],
            "true_spread_pct": bd["true_spread_pct"],
            "role_spreads": bd.get("role_spreads", {}),
            "centrality": centrality,
            "cluster_name": node.get("cluster_name", "Generalist"),
            "fiedler": node.get("fiedler", 0.0),
            "mastery_delta": mastery["mastery_delta"],
            "scaling_archetype": scaling["archetype"],
        },
        "role_distribution": _build_role_distribution(parts_summary, champion_id),
        "context": ctx,
        "item_slots": aggregate_item_slots_from_summary(item_summary, context=ctx, min_games=min_games, min_pick_share=0.025),
        "runes": aggregate_rune_wpa_from_summary(rune_summary, n_games, wr, min_games=max(5, min_games // 2)),
        "scaling": scaling,
        "mastery": mastery,
        "synergies": best_synergies,
        "anti_synergies": worst_synergies,
        "counters_strong": best_vs,
        "counters_weak": worst_vs,
        "offlane_counters": format_offlane_counters_by_role(bundle["counters_all"], champion_id, effective_role),
    }


@router.get("/champions/{champion_id}")
def champion_detail(
    champion_id: int,
    f: FilterDep,
    context: str = Query("all"),
    min_games: int = Query(15, ge=1, le=500),
) -> dict[str, Any]:
    ctx = _normalize_context(context)
    dkey = (champion_id, *_cache_key(f), ctx, min_games)
    return champion_detail_cache.get_or_compute(dkey, lambda: _compute_champion_detail(champion_id, f, ctx, min_games))


def _filter_pair_roles(df: pd.DataFrame, ra: str, rb: str) -> pd.DataFrame:
    if ra != "ALL" and "role_a" in df.columns:
        df = df[df["role_a"].str.upper() == ra]
    if rb != "ALL" and "role_b" in df.columns:
        df = df[df["role_b"].str.upper() == rb]
    return df


def _format_pair_summary(games: int, wins: float, exp_wr: float, shrunk_delta: float) -> dict[str, Any]:
    raw_wr = wins / max(1, games)
    return {
        "games": games,
        "win_rate": round(raw_wr * 100.0, 2),
        "expected_wr": round(exp_wr * 100.0, 2),
        "raw_delta": round((raw_wr - exp_wr) * 100.0, 2),
        "shrunk_delta": round(shrunk_delta * 100.0, 2),
    }


def _summarize_matchup_pair(bundle: PairBundle, champ_a: int, champ_b: int, ra: str, rb: str) -> dict[str, Any]:
    counters_all = bundle["counters_all"]
    row = _filter_pair_roles(
        counters_all[(counters_all["champ_a"] == champ_a) & (counters_all["champ_b"] == champ_b)], ra, rb
    )
    if not row.empty:
        games_s = row["games"].astype(float)
        denom = max(1.0, float(games_s.sum()))
        return _format_pair_summary(
            int(games_s.sum()),
            float(row["wins"].sum()),
            float((row["expected_wr"].astype(float) * games_s).sum() / denom),
            float((row["shrunk_delta"].astype(float) * games_s).sum() / denom),
        )

    pair_all = bundle["pair_all"]
    if pair_all.empty:
        return {"games": 0, "win_rate": 50.0, "expected_wr": 50.0, "raw_delta": 0.0, "shrunk_delta": 0.0}
    sub = _filter_pair_roles(
        pair_all[
            (pair_all["relation"] == "counter")
            & (pair_all["champ_a"] == champ_a)
            & (pair_all["champ_b"] == champ_b)
        ],
        ra,
        rb,
    )
    if sub.empty:
        return {"games": 0, "win_rate": 50.0, "expected_wr": 50.0, "raw_delta": 0.0, "shrunk_delta": 0.0}
    role_wr, champ_wr, _, _, global_wr = _base_champ_stats(bundle["parts_summary"])
    role_matrix = bundle["role_spread_matrix"]
    p_a = np.array([role_wr.get((int(c), str(r).upper()), champ_wr.get(int(c), global_wr)) for c, r in zip(sub["champ_a"], sub["role_a"], strict=False)], dtype=float)
    p_b = np.array([role_wr.get((int(c), str(r).upper()), champ_wr.get(int(c), global_wr)) for c, r in zip(sub["champ_b"], sub["role_b"], strict=False)], dtype=float)
    exp_arr = _from_odds(_odds(p_a) / _odds(p_b))
    games_f = sub["games"].astype(float).to_numpy()
    wins_f = sub["wins"].astype(float).to_numpy()
    eff_prior = np.array([float(np.clip(0.25 / max(role_matrix.get((str(r1).upper(), str(r2).upper()), 0.008), 0.002) ** 2, 100.0, 5000.0)) for r1, r2 in zip(sub["role_a"], sub["role_b"], strict=False)], dtype=float)
    shrunk_arr = (games_f / (games_f + eff_prior)) * ((wins_f / np.maximum(games_f, 1.0)) - exp_arr)
    denom = max(1.0, float(games_f.sum()))
    return _format_pair_summary(
        int(games_f.sum()),
        float(wins_f.sum()),
        float((exp_arr * games_f).sum() / denom),
        float((shrunk_arr * games_f).sum() / denom),
    )


@router.get("/matchups/{champ_a}/{champ_b}")
def matchup_detail(
    champ_a: int,
    champ_b: int,
    f: FilterDep,
    role_a: str | None = Query(None),
    role_b: str | None = Query(None),
) -> dict[str, Any]:
    ra, rb = (role_a or "ALL").upper(), (role_b or "ALL").upper()
    mkey = (champ_a, champ_b, *_cache_key(f, ignore_role=True), ra, rb)

    def _compute() -> dict[str, Any]:
        repo = get_repository()
        f_all, fa, fb = replace(f, role="ALL"), replace(f, role=ra), replace(f, role=rb)
        with ThreadPoolExecutor(max_workers=5) as pool:
            f_bundle = pool.submit(_get_pair_bundle, repo, f_all)
            f_sca_m = pool.submit(repo.fetch_scaling_minute_agg, fa, champ_a)
            f_scb_m = pool.submit(repo.fetch_scaling_minute_agg, fb, champ_b)
            f_items = pool.submit(repo.fetch_matchup_item_events, f_all, champ_a, champ_b, role_a=ra, role_b=rb)
            f_tier = pool.submit(repo.fetch_matchup_tier_breakdown, f_all, champ_a, champ_b, role_a=ra, role_b=rb)
            bundle = f_bundle.result()
            sca_m, scb_m = f_sca_m.result(), f_scb_m.result()
            matchup_items, tier_df = f_items.result(), f_tier.result()

        tier_map = {str(r["avg_tier"]): r for _, r in tier_df.iterrows()} if not tier_df.empty else {}
        tier_rows = [
            {"tier": t, "games": int(tier_map[t]["games"]), "win_rate": round(float(tier_map[t]["wins"]) / max(1, int(tier_map[t]["games"])) * 100.0, 2)}
            for t in TIER_ORDER
            if t in tier_map
        ]
        return {
            "champ_a": ddragon.get_champion(champ_a),
            "champ_b": ddragon.get_champion(champ_b),
            "summary": _summarize_matchup_pair(bundle, champ_a, champ_b, ra, rb),
            "scaling_a": compute_scaling_curve_from_aggs(sca_m),
            "scaling_b": compute_scaling_curve_from_aggs(scb_m),
            "item_slots": aggregate_item_slots(matchup_items, min_games=3, min_pick_share=0.05),
            "tier_breakdown": tier_rows,
        }

    return matchup_detail_cache.get_or_compute(mkey, _compute)


@router.get("/spectral")
def spectral_explorer(f: FilterDep) -> dict[str, Any]:
    return dict(_get_pair_bundle(get_repository(), f)["topo"])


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
    f = QueryFilters(start_date=body.start_date, end_date=body.end_date, tier=body.tier or "ALL", region=body.region or "ALL", role="ALL")
    bundle = _get_pair_bundle(get_repository(), f)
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
