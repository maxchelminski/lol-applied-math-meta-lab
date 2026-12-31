"""MachineLoLing Odds-Ratio Synergy, Counter, & 5-Role Blindability Engine.

Methodologies (Joseph Zinski, videos 3t5dEYyLua0 & j7tOMY-HAsk):
  - Role-conditioned Empirical Bayes base champion win rates.
  - Odds-Ratio expected win rates:
      Synergy: O_exp = (O(p_A) * O(p_B)) / O(p_global)
      Counter: O_exp = O(p_A) / O(p_B)
  - Strong EB shrinkage (prior_weight=300) matching true League matchup spread (~2-3%).
  - Unbiased binomial-noise-corrected True Spread σ per opposing role using expected_wr.
  - Low-sample gating (returns None instead of fake 0.00% / 100 blindability).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import norm, rankdata

from app.ddragon import ddragon

ALL_ROLES = ["TOP", "JUNGLE", "MID", "BOT", "SUPPORT"]
MIN_ROLE_GAMES_FOR_SPREAD = 40
MIN_ROLE_GAMES_FOR_BASE_WR = 15


def _odds(p: np.ndarray) -> np.ndarray:
    p_clip = np.clip(p, 0.05, 0.95)
    return np.asarray(p_clip / (1.0 - p_clip), dtype=float)


def _from_odds(o: np.ndarray) -> np.ndarray:
    o_clip = np.clip(o, 0.02, 50.0)
    return np.asarray(o_clip / (1.0 + o_clip), dtype=float)


def _base_champ_stats(participants_df: pd.DataFrame) -> tuple[dict[tuple[int, str], float], dict[int, float], float]:
    if participants_df.empty:
        return {}, {}, 0.5
    if "games" in participants_df.columns and "wins" in participants_df.columns:
        total_games = float(participants_df["games"].sum())
        global_wr = float(participants_df["wins"].sum()) / max(1.0, total_games)
        g_champ = participants_df.groupby("champion_id", as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
        g_role = participants_df.groupby(["champion_id", "role"], as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
    else:
        global_wr = float(participants_df["win"].astype(float).mean())
        g_champ = participants_df.groupby("champion_id", as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
        g_role = participants_df.groupby(["champion_id", "role"], as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
    champ_wr = {
        int(r["champion_id"]): float(r["wins"] + 25.0 * global_wr) / float(r["games"] + 25.0)
        for _, r in g_champ.iterrows()
    }
    role_wr: dict[tuple[int, str], float] = {}
    for _, r in g_role.iterrows():
        cid, role, n = int(r["champion_id"]), str(r["role"]).upper(), float(r["games"])
        base = champ_wr.get(cid, global_wr)
        role_wr[(cid, role)] = float(r["wins"] + 25.0 * base) / (n + 25.0) if n >= MIN_ROLE_GAMES_FOR_BASE_WR else base
    return role_wr, champ_wr, global_wr


def compute_regularized_pairs(
    pair_df: pd.DataFrame,
    participants_df: pd.DataFrame,
    relation: str,
    prior_weight: float = 300.0,
    min_games: int = 5,
    same_role_only: bool = False,
) -> pd.DataFrame:
    """Compute Odds-Ratio normalized, Empirical Bayes regularized pairwise deltas."""
    cols = ["champ_a", "role_a", "champ_b", "role_b", "games", "wins", "raw_wr", "expected_wr", "raw_delta", "shrunk_delta"]
    if pair_df.empty:
        return pd.DataFrame(columns=cols)

    df = pair_df[pair_df["relation"] == relation].copy()
    if df.empty:
        return pd.DataFrame(columns=cols)
    if "role_a" not in df.columns or "role_b" not in df.columns:
        df["role_a"], df["role_b"] = "MID", "MID"
    if same_role_only:
        df = df[df["role_a"] == df["role_b"]]

    df = df.groupby(["champ_a", "role_a", "champ_b", "role_b"], as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
    df = df[(df["champ_a"] != df["champ_b"]) & (df["games"] >= min_games)]
    if df.empty:
        return pd.DataFrame(columns=cols)

    role_wr, champ_wr, global_wr = _base_champ_stats(participants_df)
    p_a = np.array(
        [role_wr.get((int(c), str(r).upper()), champ_wr.get(int(c), global_wr)) for c, r in zip(df["champ_a"], df["role_a"], strict=False)],
        dtype=float,
    )
    p_b = np.array(
        [role_wr.get((int(c), str(r).upper()), champ_wr.get(int(c), global_wr)) for c, r in zip(df["champ_b"], df["role_b"], strict=False)],
        dtype=float,
    )
    o_a, o_b = _odds(p_a), _odds(p_b)
    o_global = float(_odds(np.array([global_wr]))[0])
    exp_wr = _from_odds((o_a * o_b) / o_global) if relation == "synergy" else _from_odds(o_a / o_b)

    games_f = df["games"].astype(float).to_numpy()
    raw_wr = df["wins"].astype(float).to_numpy() / np.maximum(games_f, 1.0)
    raw_delta = raw_wr - exp_wr
    df["raw_wr"] = raw_wr
    df["expected_wr"] = exp_wr
    df["raw_delta"] = raw_delta
    if relation == "counter":
        role_matrix = compute_role_spread_matrix(df)
        eff_prior = np.array(
            [
                float(
                    np.clip(
                        0.25 / max(role_matrix.get((str(ra).upper(), str(rb).upper()), 0.008), 0.0015) ** 2,
                        100.0,
                        1500.0,
                    )
                )
                for ra, rb in zip(df["role_a"], df["role_b"], strict=False)
            ],
            dtype=float,
        )
    else:
        eff_prior = np.full(len(df), prior_weight, dtype=float)
    df["shrunk_delta"] = (games_f / (games_f + eff_prior)) * raw_delta
    return df


def _cell_weighted_var(sub_df: pd.DataFrame) -> tuple[float | None, float]:
    """Games-weighted mean within-champion variance inside one (role_a, role_b) cell."""
    if sub_df.empty:
        return None, 0.0
    if "champ_a" not in sub_df.columns:
        return _true_var_from_frame(sub_df), float(sub_df["games"].sum())
    w_var_sum = 0.0
    w_games_sum = 0.0
    for _, cgrp in sub_df.groupby("champ_a"):
        var_c = _true_var_from_frame(cgrp)
        if var_c is None:
            continue
        ng = float(cgrp["games"].sum())
        w_var_sum += var_c * ng
        w_games_sum += ng
    if w_games_sum <= 0.0:
        return None, 0.0
    return w_var_sum / w_games_sum, w_games_sum


def compute_role_spread_matrix(counters_df: pd.DataFrame) -> dict[tuple[str, str], float]:
    """Compute pure data-driven 5x5 (my_role, enemy_role) true spread matrix."""
    if counters_df.empty or "role_a" not in counters_df.columns or "role_b" not in counters_df.columns:
        return {(ra, rb): 0.008 for ra in ALL_ROLES for rb in ALL_ROLES}
    raw_cells: dict[tuple[str, str], tuple[float, float]] = {}
    weighted_var_sum = 0.0
    total_w = 0.0
    for ra in ALL_ROLES:
        for rb in ALL_ROLES:
            sub = counters_df[(counters_df["role_a"] == ra) & (counters_df["role_b"] == rb)]
            cell_var, n_games = _cell_weighted_var(sub)
            if cell_var is None:
                continue
            raw_cells[(ra, rb)] = (cell_var, n_games)
            weighted_var_sum += cell_var * n_games
            total_w += n_games
    global_var = max(1e-6, (weighted_var_sum / total_w) if total_w > 0.0 else 0.008**2)
    matrix: dict[tuple[str, str], float] = {}
    for ra in ALL_ROLES:
        for rb in ALL_ROLES:
            cell = raw_cells.get((ra, rb))
            if cell is None:
                matrix[(ra, rb)] = math.sqrt(global_var)
            else:
                cell_var, n_games = cell
                w = n_games / (n_games + 500.0)
                matrix[(ra, rb)] = math.sqrt(max(1e-6, w * cell_var + (1.0 - w) * global_var))
    return matrix


def _true_var_from_frame(sub_df: pd.DataFrame) -> float | None:
    """Unbiased unclipped Bessel-corrected matchup variance (returns None if too sparse)."""
    if len(sub_df) < 2 or float(sub_df["games"].sum()) < MIN_ROLE_GAMES_FOR_SPREAD:
        return None
    n = sub_df["games"].astype(float).to_numpy()
    d = sub_df["raw_delta"].astype(float).to_numpy()
    p_exp = np.clip(sub_df["expected_wr"].astype(float).to_numpy(), 0.05, 0.95)
    w = n / np.maximum(n.sum(), 1.0)
    mean_d = float(np.sum(w * d))
    var_obs = float(np.sum(w * (d - mean_d) ** 2))
    var_noise = float(np.sum(w * (1.0 - w) * (p_exp * (1.0 - p_exp)) / np.maximum(n, 1.0)))
    denom = 1.0 - float(np.sum(w * w))
    if denom <= 1e-6:
        return None
    return float((var_obs - var_noise) / denom)


def _champ_role_spreads(
    grp: pd.DataFrame,
    my_role: str,
    matrix: dict[tuple[str, str], float],
) -> tuple[dict[str, float], list[float]]:
    role_spreads: dict[str, float] = {}
    sigmas: list[float] = []
    for role in ALL_ROLES:
        prior_var = matrix.get((my_role, role), 0.008) ** 2
        r_grp = grp[grp["role_b"] == role]
        n_role = float(r_grp["games"].sum()) if not r_grp.empty else 0.0
        emp_var = _true_var_from_frame(r_grp) if not r_grp.empty else None
        if emp_var is not None:
            w = n_role / (n_role + 400.0)
            var_r = max(0.15 * prior_var, w * emp_var + (1.0 - w) * prior_var)
        else:
            var_r = prior_var
        sigma = math.sqrt(var_r)
        role_spreads[role] = round(sigma * 100.0, 2)
        sigmas.append(sigma)
    return role_spreads, sigmas


def compute_blindability_details(
    counters_all_roles_df: pd.DataFrame,
    counter_threshold: float = 0.03,
    role_spread_matrix: dict[tuple[str, str], float] | None = None,
) -> dict[int, dict[str, Any]]:
    """Compute EB-shrunk 5-role draft spread & percentile blindability per champion."""
    if counters_all_roles_df.empty:
        return {}
    matrix = role_spread_matrix or compute_role_spread_matrix(counters_all_roles_df)
    out: dict[int, dict[str, Any]] = {}
    eligible_by_role: dict[str, list[tuple[int, float]]] = {}

    for cid, grp in counters_all_roles_df.groupby("champ_a"):
        cid_i = int(cid)
        if "role_a" in grp.columns:
            role_totals = grp.groupby("role_a")["games"].sum()
            my_role = str(role_totals.idxmax()).upper() if not role_totals.empty else "MID"
            role_grp = grp[grp["role_a"].str.upper() == my_role]
        else:
            my_role = "MID"
            role_grp = grp
        total_games = float(role_grp["games"].sum())
        role_spreads, sigmas = _champ_role_spreads(role_grp, my_role, matrix)
        sigma_total = math.sqrt(sum(s**2 for s in sigmas))

        if (total_games / 5.0) >= 50.0 and sigmas:
            eligible_by_role.setdefault(my_role, []).append((cid_i, sigma_total))
            true_spread_pct: float | None = round(sigma_total * 100.0, 2)
            counter_risk_pct: float | None = round(float(norm.cdf(-counter_threshold / max(sigma_total, 1e-6))) * 100.0, 1)
        else:
            true_spread_pct = None
            counter_risk_pct = None

        out[cid_i] = {
            "blindability": None,
            "counter_risk_pct": counter_risk_pct,
            "true_spread_pct": true_spread_pct,
            "role_spreads": role_spreads,
        }

    # Rank blindability strictly within each champion's own role (prevents Top vs ADC/Sup distortion)
    for role_items in eligible_by_role.values():
        n_el = len(role_items)
        totals = [s for _, s in role_items]
        ranks = rankdata(totals, method="average")
        for idx, (cid_i, _) in enumerate(role_items):
            pct = (1.0 - (float(ranks[idx]) - 1.0) / max(1, n_el - 1)) * 100.0 if n_el > 1 else 50.0
            out[cid_i]["blindability"] = round(float(pct), 1)
    return out


def format_champion_pairs(
    pair_df: pd.DataFrame,
    champion_id: int,
    limit: int = 8,
    same_role_only: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if pair_df.empty:
        return [], []
    sub = pair_df[pair_df["champ_a"] == champion_id].copy()
    if same_role_only and "role_a" in sub.columns and "role_b" in sub.columns:
        sub = sub[sub["role_a"] == sub["role_b"]]
    if sub.empty:
        return [], []

    # Game-weighted rollup across role pairs
    sub["_exp_w"] = sub["expected_wr"].astype(float) * sub["games"].astype(float)
    sub["_shrunk_w"] = sub["shrunk_delta"].astype(float) * sub["games"].astype(float)
    sub = sub.groupby("champ_b", as_index=False).agg(
        games=("games", "sum"),
        wins=("wins", "sum"),
        _exp_w=("_exp_w", "sum"),
        _shrunk_w=("_shrunk_w", "sum"),
    )
    games_f = sub["games"].astype(float).clip(lower=1.0)
    sub["raw_wr"] = sub["wins"].astype(float) / games_f
    sub["expected_wr"] = sub["_exp_w"] / games_f
    sub["raw_delta"] = sub["raw_wr"] - sub["expected_wr"]
    sub["shrunk_delta"] = sub["_shrunk_w"] / games_f

    def _serialize(rows: pd.DataFrame) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for _, r in rows.iterrows():
            cid = int(r["champ_b"])
            meta = ddragon.get_champion(cid)
            result.append({
                "champion_id": cid,
                "name": meta["name"],
                "icon_url": meta["icon_url"],
                "games": int(r["games"]),
                "win_rate": round(float(r["raw_wr"]) * 100.0, 2),
                "expected_wr": round(float(r["expected_wr"]) * 100.0, 2),
                "raw_delta": round(float(r["raw_delta"]) * 100.0, 2),
                "delta": round(float(r["shrunk_delta"]) * 100.0, 2),
            })
        return result

    positive = sub[sub["shrunk_delta"] > 0].sort_values("shrunk_delta", ascending=False).head(limit)
    negative = sub[sub["shrunk_delta"] < 0].sort_values("shrunk_delta", ascending=True).head(limit)
    return _serialize(positive), _serialize(negative)
