"""Spectral Graph Theory comp map & transparent Draft Recommender.

Improvements:
  - Games-weighted synergy aggregation (never unweighted across roles).
  - Positive-only synergy graph (no +0.05 shift, no unobserved 0.0 edges).
  - Connected-component guard (skips near-zero eigenvalues).
  - Ng-Jordan-Weiss row L2 normalization before K-Means clustering.
  - Deterministic eigenvector sign orientation (anchor highest-games champion > 0).
  - Additive Draft Recommender in plain Expected Win Rate Lift (%) with flex-role support.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.linalg import eigh
from sklearn.cluster import KMeans

from app.analytics.interactions import ALL_ROLES, compute_synergy_team_fit
from app.ddragon import ddragon


def _weighted_pair_map(df: pd.DataFrame) -> dict[tuple[int, int], float]:
    """Games-weighted mean shrunk_delta (%) per (champ_a, champ_b)."""
    if df.empty:
        return {}
    tmp = df[["champ_a", "champ_b", "games", "shrunk_delta"]].copy()
    tmp["_w"] = tmp["shrunk_delta"].astype(float) * tmp["games"].astype(float)
    agg = tmp.groupby(["champ_a", "champ_b"], as_index=False).agg(games=("games", "sum"), w=("_w", "sum"))
    return {
        (int(r["champ_a"]), int(r["champ_b"])): float(r["w"]) / max(1.0, float(r["games"])) * 100.0
        for _, r in agg.iterrows()
    }


def _weighted_role_pair_map(df: pd.DataFrame) -> dict[tuple[int, str, int, str], float]:
    """Games-weighted mean shrunk_delta (%) per (champ_a, role_a, champ_b, role_b)."""
    if df.empty or "role_a" not in df.columns or "role_b" not in df.columns:
        return {}
    tmp = df[["champ_a", "role_a", "champ_b", "role_b", "games", "shrunk_delta"]].copy()
    tmp["_w"] = tmp["shrunk_delta"].astype(float) * tmp["games"].astype(float)
    agg = tmp.groupby(["champ_a", "role_a", "champ_b", "role_b"], as_index=False).agg(games=("games", "sum"), w=("_w", "sum"))
    return {
        (int(r["champ_a"]), str(r["role_a"]).upper(), int(r["champ_b"]), str(r["role_b"]).upper()): (
            float(r["w"]) / max(1.0, float(r["games"])) * 100.0
        )
        for _, r in agg.iterrows()
    }


def _participant_maps(
    participants_df: pd.DataFrame,
) -> tuple[dict[int, int], dict[int, float], dict[int, str], dict[int, set[str]]]:
    if participants_df.empty:
        return {}, {}, {}, {}
    if "games" in participants_df.columns and "wins" in participants_df.columns:
        pg = participants_df.groupby("champion_id", as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
        rm = participants_df.groupby(["champion_id", "role"], as_index=False).agg(rg=("games", "sum"), rwins=("wins", "sum"))
    else:
        pg = participants_df.groupby("champion_id", as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
        rm = participants_df.groupby(["champion_id", "role"], as_index=False).agg(rg=("win", "count"), rwins=("win", "sum"))
    games_map = {int(r["champion_id"]): int(r["games"]) for _, r in pg.iterrows()}
    wr_map = {int(r["champion_id"]): round(float(r["wins"]) / max(1, int(r["games"])) * 100.0, 2) for _, r in pg.iterrows()}
    rm_sorted = rm.sort_values("rg", ascending=False)
    primary_rows = rm_sorted.drop_duplicates("champion_id")
    role_map = {int(r["champion_id"]): str(r["role"]) for _, r in primary_rows.iterrows()}
    primary_wr_map = {
        int(r["champion_id"]): float(r["rwins"]) / max(1, int(r["rg"])) * 100.0
        for _, r in primary_rows.iterrows()
    }
    flex_roles: dict[int, set[str]] = {
        cid: {r.upper()} for cid, r in role_map.items()
    }
    for _, r in rm.iterrows():
        cid, role, rg = int(r["champion_id"]), str(r["role"]).upper(), int(r["rg"])
        role_wr = float(r["rwins"]) / max(1, rg) * 100.0
        total = max(1, games_map.get(cid, 1))
        if rg >= 200 and (rg / total) >= 0.15 and role_wr >= primary_wr_map.get(cid, 50.0) - 1.5:
            flex_roles.setdefault(cid, set()).add(role)
    return games_map, wr_map, role_map, flex_roles


def _build_positive_knn_adjacency(raw_vals: np.ndarray, k_neighbors: int) -> np.ndarray:
    """Keep ONLY positive regularized synergy weights for top-k neighbors."""
    n = raw_vals.shape[0]
    k = min(k_neighbors, n - 1)
    adj_knn = np.zeros_like(raw_vals, dtype=np.float64)
    for i in range(n):
        row = raw_vals[i]
        for j in np.argsort(row)[-k:]:
            if row[j] > 0.0:
                adj_knn[i, j] = float(row[j])
    return np.maximum(adj_knn, adj_knn.T)


def _compute_embedding(
    raw_vals: np.ndarray,
    anchor_idx: int,
    k_neighbors: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n = raw_vals.shape[0]
    adj_knn = _build_positive_knn_adjacency(raw_vals, k_neighbors)
    deg = np.sum(adj_knn, axis=1, dtype=np.float64)
    safe_deg = np.where(deg > 0, deg, 1.0)
    d_inv_sqrt = np.where(deg > 0, np.power(safe_deg, -0.5), 0.0)
    d_inv = np.diag(d_inv_sqrt)
    l_sym = np.asarray(np.eye(n, dtype=np.float64) - d_inv @ adj_knn @ d_inv, dtype=np.float64)
    evals, evecs = eigh(l_sym)

    # Skip zero eigenvalues from disconnected components
    non_zero = [i for i, lam in enumerate(evals) if lam > 1e-8]
    idx1 = non_zero[0] if len(non_zero) >= 1 else min(1, n - 1)
    idx2 = non_zero[1] if len(non_zero) >= 2 else idx1
    x_axis = evecs[:, idx1].copy()
    y_axis = evecs[:, idx2].copy() if idx2 != idx1 else np.zeros(n)

    # Deterministic sign orientation anchored on highest-games champion
    if x_axis[anchor_idx] < 0:
        x_axis = -x_axis
    if y_axis[anchor_idx] < 0:
        y_axis = -y_axis

    # Ng-Jordan-Weiss row L2 normalization before K-Means
    emb_cols = non_zero[: min(5, len(non_zero))] or [min(1, n - 1)]
    u_mat = evecs[:, emb_cols]
    norms = np.linalg.norm(u_mat, axis=1, keepdims=True)
    u_norm = np.where(norms > 1e-8, u_mat / np.maximum(norms, 1e-8), 0.0)
    n_clusters = min(6, max(2, n // 6))
    labels = KMeans(n_clusters=n_clusters, random_state=5, n_init=10).fit_predict(u_norm)
    return x_axis, y_axis, labels


def compute_spectral_topology(
    synergy_df: pd.DataFrame,
    counters_df: pd.DataFrame,
    participants_df: pd.DataFrame,
    blindability_map: dict[int, float | None] | None = None,
    k_neighbors: int = 6,
) -> dict[str, Any]:
    if synergy_df.empty:
        return {"nodes": [], "clusters": []}

    syn_w = synergy_df[["champ_a", "champ_b", "games", "shrunk_delta"]].copy()
    syn_w["_w"] = syn_w["shrunk_delta"].astype(float) * syn_w["games"].astype(float)
    syn_agg = syn_w.groupby(["champ_a", "champ_b"], as_index=False).agg(games=("games", "sum"), w=("_w", "sum"))
    syn_agg["delta"] = syn_agg["w"] / syn_agg["games"].clip(lower=1.0)

    piv = syn_agg.pivot(index="champ_a", columns="champ_b", values="delta")
    all_champs = sorted(set(piv.index.tolist()) | set(piv.columns.tolist()))
    if len(all_champs) < 4:
        return {"nodes": [], "clusters": []}

    adj_df = piv.reindex(index=all_champs, columns=all_champs).fillna(0.0).astype(float)
    raw_vals = (0.5 * (adj_df + adj_df.T)).to_numpy(dtype=np.float64, copy=True)
    np.fill_diagonal(raw_vals, 0.0)

    games_map, wr_map, role_map, flex_roles = _participant_maps(participants_df)
    anchor_idx = max(range(len(all_champs)), key=lambda i: games_map.get(int(all_champs[i]), 0))
    x_axis, y_axis, labels = _compute_embedding(raw_vals, anchor_idx, k_neighbors)
    syn_mat = synergy_df.attrs.get("role_spread_matrix")
    team_fit_map = compute_synergy_team_fit(synergy_df, synergy_role_matrix=syn_mat if isinstance(syn_mat, dict) else None)

    # Label clusters with plain anchor names (ordered along axis 1)
    cluster_members: dict[int, list[tuple[int, float, int]]] = {}
    for idx, cid in enumerate(all_champs):
        cid_i = int(cid)
        cluster_members.setdefault(int(labels[idx]), []).append((cid_i, float(x_axis[idx]), games_map.get(cid_i, 0)))
    ordered_cls = sorted(cluster_members, key=lambda cl: float(np.mean([m[1] for m in cluster_members[cl]])))
    cluster_name_map: dict[int, str] = {}
    for rank_idx, cl in enumerate(ordered_cls):
        top_names = [ddragon.get_champion(cid)["name"] for cid, _, _ in sorted(cluster_members[cl], key=lambda x: x[2], reverse=True)[:2]]
        cluster_name_map[cl] = f"Group {rank_idx + 1} · {', '.join(top_names)}"

    nodes: list[dict[str, Any]] = []
    for idx, cid in enumerate(all_champs):
        cid_i = int(cid)
        cl = int(labels[idx])
        meta = ddragon.get_champion(cid_i)
        nodes.append({
            "champion_id": cid_i,
            "name": meta["name"],
            "icon_url": meta["icon_url"],
            "role": role_map.get(cid_i, "MID"),
            "roles": sorted(flex_roles.get(cid_i, {role_map.get(cid_i, "MID")})),
            "games": games_map.get(cid_i, 0),
            "win_rate": wr_map.get(cid_i, 50.0),
            "cluster_id": cl,
            "cluster_name": cluster_name_map[cl],
            "fiedler": round(float(x_axis[idx]), 4),
            "dim3": round(float(y_axis[idx]), 4),
            "centrality": round(team_fit_map.get(cid_i, 50.0), 1),
            "blindability": (blindability_map or {}).get(cid_i),
        })

    clusters = [
        {
            "cluster_id": cl,
            "name": cluster_name_map[cl],
            "size": len(cluster_members[cl]),
            "avg_wr": round(float(np.mean([wr_map.get(cid, 50.0) for cid, _, _ in cluster_members[cl]])), 2),
            "champions": [ddragon.get_champion(cid)["name"] for cid, _, _ in sorted(cluster_members[cl], key=lambda x: x[2], reverse=True)[:8]],
        }
        for cl in ordered_cls
    ]
    return {"nodes": nodes, "clusters": clusters}


@dataclass(frozen=True)
class _DraftContext:
    allies: list[int]
    enemies: list[int]
    ally_roles: dict[int, str]
    enemy_roles: dict[int, str]
    node_map: dict[int, dict[str, Any]]
    ctr_map: dict[tuple[int, int], float]
    ctr_role_map: dict[tuple[int, str, int, str], float]
    blind_details: dict[int, dict[str, Any]]
    role_spreads: dict[tuple[str, str], float]
    centroid: tuple[float, float] | None
    median_dist: float


def _resolve_candidate_role(node: dict[str, Any], role_filter: str) -> str | None:
    if role_filter != "ALL":
        return role_filter if role_filter in node.get("roles", [node["role"]]) else None
    return str(node["role"])


def _build_centroid(allies: list[int], node_map: dict[int, dict[str, Any]]) -> tuple[tuple[float, float] | None, float]:
    ally_coords = [
        (float(node_map[a]["fiedler"]), float(node_map[a]["dim3"]))
        for a in allies
        if a in node_map
    ]
    if not ally_coords:
        return None, 1.0
    cx = sum(p[0] for p in ally_coords) / len(ally_coords)
    cy = sum(p[1] for p in ally_coords) / len(ally_coords)
    dists = [math.hypot(float(n["fiedler"]) - cx, float(n["dim3"]) - cy) for n in node_map.values()]
    median_dist = float(np.median(dists)) if dists else 1.0
    return (cx, cy), max(median_dist, 1e-6)


def _spectral_comp_fit(node: dict[str, Any], ctx: _DraftContext) -> float:
    if ctx.centroid is None:
        base = 0.12 * ((float(node["centrality"]) - 50.0) / 50.0)
        if not ctx.enemies:
            n_roles = len(node.get("roles", [node["role"]]))
            flex_bonus = 0.12 if n_roles >= 3 else 0.07 if n_roles == 2 else 0.0
            return base + flex_bonus
        return base
    d = math.hypot(float(node["fiedler"]) - ctx.centroid[0], float(node["dim3"]) - ctx.centroid[1])
    norm = max(-1.0, min(1.0, (ctx.median_dist - d) / ctx.median_dist))
    return 0.15 * norm


def _counter_fit_score(cid: int, cand_role: str, ctx: _DraftContext) -> float:
    total = 0.0
    for e in ctx.enemies:
        e_role = (ctx.enemy_roles.get(e) or str(ctx.node_map.get(e, {}).get("role", ""))).upper()
        if ctx.ctr_role_map:
            total += ctx.ctr_role_map.get((cid, cand_role, e, e_role), 0.0)
        else:
            total += ctx.ctr_map.get((cid, e), 0.0)
    return total


def _unrevealed_spread_pct(cid: int, cand_role: str, revealed_roles: set[str], ctx: _DraftContext) -> float:
    """Remaining counter spread (%) across enemy roles not yet revealed, in quadrature."""
    if len(revealed_roles) >= len(ALL_ROLES):
        return 0.0
    details = ctx.blind_details.get(cid, {})
    by_role = details.get("role_spreads_by_role", {})
    primary_role = str(ctx.node_map.get(cid, {}).get("role", "")).upper()
    if cand_role in by_role:
        champ_spreads: dict[str, Any] = by_role[cand_role]
    elif cand_role == primary_role:
        champ_spreads = details.get("role_spreads", {})
    else:
        champ_spreads = {}
    var_sum = 0.0
    for r in ALL_ROLES:
        if r in revealed_roles:
            continue
        champ_s = float(champ_spreads.get(r, 0.0))
        eff_s = champ_s if champ_s > 0.0 else ctx.role_spreads.get((cand_role, r), 0.008) * 100.0
        var_sum += eff_s * eff_s
    return math.sqrt(var_sum)


def _resolve_cand_blindability(node: dict[str, Any], cid: int, cand_role: str, ctx: _DraftContext) -> Any:
    by_role = ctx.blind_details.get(cid, {}).get("by_role", {})
    if cand_role in by_role:
        return by_role[cand_role].get("blindability")
    return node.get("blindability")


def _compute_blind_bonuses(
    candidates: list[tuple[dict[str, Any], int, str]],
    revealed_roles: set[str],
    ctx: _DraftContext,
) -> dict[int, float]:
    """Within-role unrevealed spread delta plus damped 25% cross-role B1 priority (% WR units)."""
    if len(ctx.enemies) >= len(ALL_ROLES) or not candidates:
        return {}
    unrev: dict[int, float] = {}
    by_role: dict[str, list[float]] = {}
    for n, cid, cand_role in candidates:
        if _resolve_cand_blindability(n, cid, cand_role, ctx) is None:
            continue
        spread = _unrevealed_spread_pct(cid, cand_role, revealed_roles, ctx)
        unrev[cid] = spread
        by_role.setdefault(cand_role, []).append(spread)
    if not unrev:
        return {}
    role_medians = {r: float(np.median(vals)) for r, vals in by_role.items()}
    global_median = float(np.median(list(role_medians.values())))
    use_cross = len(role_medians) > 1
    return {
        cid: float(
            np.clip(
                0.35
                * (
                    (role_medians[cand_role] - unrev[cid])
                    + (0.25 * (global_median - role_medians[cand_role]) if use_cross else 0.0)
                ),
                -0.60,
                0.40,
            )
        )
        for _, cid, cand_role in candidates
        if cid in unrev
    }


def recommend_draft_picks(  # noqa: PLR0913 - public API accepts optional role maps and empirical spreads
    allies: list[int],
    enemies: list[int],
    target_role: str | None,
    topology: dict[str, Any],
    synergy_df: pd.DataFrame,
    counters_df: pd.DataFrame,
    *,
    top_n: int = 8,
    ally_roles: dict[int, str] | None = None,
    enemy_roles: dict[int, str] | None = None,
    blind_details: dict[int, dict[str, Any]] | None = None,
    role_spread_matrix: dict[tuple[str, str], float] | None = None,
) -> list[dict[str, Any]]:
    """Unbiased Draft Fit recommender (no base win-rate bias)."""
    nodes = topology.get("nodes", [])
    if not nodes:
        return []
    node_map = {int(n["champion_id"]): n for n in nodes}
    banned = set(allies) | set(enemies)
    syn_role_map = _weighted_role_pair_map(synergy_df)
    ctr_map = _weighted_pair_map(counters_df)
    ctr_role_map = _weighted_role_pair_map(counters_df)
    role_filter = (target_role or "ALL").upper()
    norm_ally_roles = {int(k): v.upper() for k, v in (ally_roles or {}).items() if v}
    norm_enemy_roles = {int(k): v.upper() for k, v in (enemy_roles or {}).items() if v}
    centroid, median_dist = _build_centroid(allies, node_map)
    ctx = _DraftContext(
        allies=allies,
        enemies=enemies,
        ally_roles=norm_ally_roles,
        enemy_roles=norm_enemy_roles,
        node_map=node_map,
        ctr_map=ctr_map,
        ctr_role_map=ctr_role_map,
        blind_details=blind_details or {},
        role_spreads=role_spread_matrix or {},
        centroid=centroid,
        median_dist=median_dist,
    )

    candidates: list[tuple[dict[str, Any], int, str]] = []
    for n in nodes:
        cid = int(n["champion_id"])
        if cid in banned:
            continue
        cand_role = _resolve_candidate_role(n, role_filter)
        if cand_role is not None:
            candidates.append((n, cid, cand_role))

    revealed_roles = {
        (norm_enemy_roles.get(e) or str(node_map.get(e, {}).get("role", ""))).upper()
        for e in enemies
    }
    blind_bonuses = _compute_blind_bonuses(candidates, revealed_roles, ctx)

    recs: list[dict[str, Any]] = []
    for n, cid, cand_role in candidates:
        syn_score = float(
            sum(
                syn_role_map.get(
                    (cid, cand_role, a, (norm_ally_roles.get(a) or str(node_map.get(a, {}).get("role", ""))).upper()),
                    0.0,
                )
                for a in allies
            )
        )
        ctr_score = _counter_fit_score(cid, cand_role, ctx)
        comp_fit_score = _spectral_comp_fit(n, ctx)
        blind_val = _resolve_cand_blindability(n, cid, cand_role, ctx)
        blind_bonus = blind_bonuses.get(cid, 0.0)
        total_score = syn_score + ctr_score + comp_fit_score + blind_bonus

        recs.append({
            "champion_id": cid,
            "name": n["name"],
            "icon_url": n["icon_url"],
            "role": cand_role,
            "cluster_name": n["cluster_name"],
            "win_rate": n["win_rate"],
            "blindability": blind_val,
            "centrality": n["centrality"],
            "synergy_score": round(syn_score, 2),
            "counter_score": round(ctr_score, 2),
            "comp_fit_score": round(comp_fit_score, 2),
            "blind_bonus": round(blind_bonus, 2),
            "total_score": round(total_score, 2),
        })

    recs.sort(key=lambda x: x["total_score"], reverse=True)
    return recs[:top_n]
