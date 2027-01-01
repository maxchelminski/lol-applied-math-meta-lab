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
from scipy.stats import norm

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


def _base_champ_stats(
    participants_df: pd.DataFrame,
) -> tuple[dict[tuple[int, str], float], dict[int, float], dict[tuple[int, str], float], dict[int, float], float]:
    if participants_df.empty:
        return {}, {}, {}, {}, 0.5
    if "games" in participants_df.columns and "wins" in participants_df.columns:
        total_games = float(participants_df["games"].sum())
        global_wr = float(participants_df["wins"].sum()) / max(1.0, total_games)
        g_champ = participants_df.groupby("champion_id", as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
        g_role = participants_df.groupby(["champion_id", "role"], as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
    else:
        global_wr = float(participants_df["win"].astype(float).mean())
        g_champ = participants_df.groupby("champion_id", as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
        g_role = participants_df.groupby(["champion_id", "role"], as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
    champ_games = {int(r["champion_id"]): float(r["games"]) for _, r in g_champ.iterrows()}
    champ_wr = {
        int(r["champion_id"]): float(r["wins"] + 25.0 * global_wr) / float(r["games"] + 25.0)
        for _, r in g_champ.iterrows()
    }
    role_wr: dict[tuple[int, str], float] = {}
    role_games: dict[tuple[int, str], float] = {}
    for _, r in g_role.iterrows():
        cid, role, n = int(r["champion_id"]), str(r["role"]).upper(), float(r["games"])
        base = champ_wr.get(cid, global_wr)
        role_games[(cid, role)] = n
        role_wr[(cid, role)] = float(r["wins"] + 25.0 * base) / (n + 25.0) if n >= MIN_ROLE_GAMES_FOR_BASE_WR else base
    return role_wr, champ_wr, role_games, champ_games, global_wr


def compute_regularized_pairs(
    pair_df: pd.DataFrame,
    participants_df: pd.DataFrame,
    relation: str,
    prior_weight: float = 300.0,
    min_games: int = 5,
    same_role_only: bool = False,
) -> pd.DataFrame:
    """Compute Odds-Ratio normalized, Empirical Bayes regularized pairwise deltas."""
    cols = ["champ_a", "role_a", "champ_b", "role_b", "games", "wins", "raw_wr", "expected_wr", "raw_delta", "noise_var", "shrunk_delta"]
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

    role_wr, champ_wr, role_games, champ_games, global_wr = _base_champ_stats(participants_df)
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
    na = np.array(
        [role_games.get((int(c), str(r).upper()), champ_games.get(int(c), 100.0)) for c, r in zip(df["champ_a"], df["role_a"], strict=False)],
        dtype=float,
    )
    nb = np.array(
        [role_games.get((int(c), str(r).upper()), champ_games.get(int(c), 100.0)) for c, r in zip(df["champ_b"], df["role_b"], strict=False)],
        dtype=float,
    )
    alpha_a = games_f / np.maximum(na + 25.0, games_f)
    alpha_b = games_f / np.maximum(nb + 25.0, games_f)
    dof_factor = np.clip(1.0 - alpha_a - alpha_b + 2.0 * alpha_a * alpha_b, 0.25, 1.0)
    p_clip = np.clip(exp_wr, 0.05, 0.95)
    df["raw_wr"] = raw_wr
    df["expected_wr"] = exp_wr
    df["raw_delta"] = raw_delta
    df["noise_var"] = (p_clip * (1.0 - p_clip) / np.maximum(games_f, 1.0)) * dof_factor
    role_matrix = compute_role_spread_matrix(df)
    low_cap, high_cap = (100.0, 5000.0) if relation == "counter" else (500.0, 8000.0)
    eff_prior = np.array(
        [
            float(
                np.clip(
                    0.25 / max(role_matrix.get((str(ra).upper(), str(rb).upper()), 0.008), 0.002) ** 2,
                    low_cap,
                    high_cap,
                )
            )
            for ra, rb in zip(df["role_a"], df["role_b"], strict=False)
        ],
        dtype=float,
    )
    _ = prior_weight  # retained for signature compatibility; replaced by empirical role-pair EB prior
    df["shrunk_delta"] = (games_f / (games_f + eff_prior)) * raw_delta
    df.attrs["role_spread_matrix"] = role_matrix
    return df


_TAU2_GRID = np.geomspace(1e-6, 0.01, 49)
_LOG_TAU2_GRID = np.log(_TAU2_GRID)
_LAMBDA_GRID = np.geomspace(0.05, 8.0, 49)
_LOG_LAMBDA_GRID = np.log(_LAMBDA_GRID)
_MATRIX_GLOBAL_PRIOR_SD = 0.70
_MATRIX_CELL_PRIOR_SD = 0.65
_LAMBDA_PRIOR_LOG_SD = 0.50


def _reml_loglik_grid(d: np.ndarray, v: np.ndarray, tau2_grid: np.ndarray | None = None) -> np.ndarray:
    """Vectorized 1D REML log-likelihood over tau2_grid for random-effects variance."""
    grid = _TAU2_GRID if tau2_grid is None else tau2_grid
    if len(d) < 2:
        return np.zeros_like(grid)
    tot = grid[:, None] + v[None, :]
    w = 1.0 / tot
    w_sum = np.sum(w, axis=1)
    mu = (w @ d) / w_sum
    resid2 = (d[None, :] - mu[:, None]) ** 2
    return np.asarray(-0.5 * (np.sum(np.log(tot), axis=1) + np.log(w_sum) + np.sum(w * resid2, axis=1)), dtype=float)


def _map_param_from_ll(
    ll: np.ndarray,
    log_grid: np.ndarray,
    prior_log: float | None,
    prior_log_sd: float,
) -> float:
    """MAP estimate on a log-spaced grid with optional log-normal prior and quadratic refinement."""
    post = ll.copy()
    if prior_log is not None:
        post = post - 0.5 * ((log_grid - prior_log) / prior_log_sd) ** 2
    idx = int(np.argmax(post))
    log_val = float(log_grid[idx])
    if 0 < idx < len(post) - 1:
        y0, y1, y2 = float(post[idx - 1]), float(post[idx]), float(post[idx + 1])
        denom = y0 - 2.0 * y1 + y2
        if denom < -1e-12:
            step = float(log_grid[idx] - log_grid[idx - 1])
            offset = max(-0.5, min(0.5, 0.5 * (y0 - y2) / denom))
            log_val += offset * step
    return float(math.exp(log_val))


def _frame_reml_ll(sub_df: pd.DataFrame, tau2_grid: np.ndarray | None = None) -> np.ndarray | None:
    """REML log-likelihood grid for one frame of pairwise deltas (None if too sparse)."""
    if len(sub_df) < 2 or float(sub_df["games"].sum()) < MIN_ROLE_GAMES_FOR_SPREAD:
        return None
    n = sub_df["games"].astype(float).to_numpy()
    d = sub_df["raw_delta"].astype(float).to_numpy()
    if "noise_var" in sub_df.columns:
        v = np.maximum(sub_df["noise_var"].astype(float).to_numpy(), 1e-8)
    else:
        p_exp = np.clip(sub_df["expected_wr"].astype(float).to_numpy(), 0.05, 0.95)
        v = (p_exp * (1.0 - p_exp)) / np.maximum(n, 1.0)
    return _reml_loglik_grid(d, v, tau2_grid)


def _cell_reml_ll(sub_df: pd.DataFrame) -> np.ndarray | None:
    """Sum within-champion REML log-likelihoods inside one (role_a, role_b) cell."""
    if sub_df.empty:
        return None
    if "champ_a" not in sub_df.columns:
        return _frame_reml_ll(sub_df)
    total_ll = np.zeros_like(_TAU2_GRID)
    has_data = False
    for _, cgrp in sub_df.groupby("champ_a"):
        ll_c = _frame_reml_ll(cgrp)
        if ll_c is not None:
            total_ll += ll_c
            has_data = True
    return total_ll if has_data else None


def _symmetrize_cell_lls(raw_lls: dict[tuple[str, str], np.ndarray]) -> tuple[dict[tuple[str, str], np.ndarray], np.ndarray]:
    sym_lls: dict[tuple[str, str], np.ndarray] = {}
    global_ll = np.zeros_like(_TAU2_GRID)
    for i, ra in enumerate(ALL_ROLES):
        ll_aa = raw_lls.get((ra, ra))
        if ll_aa is not None:
            half_aa = 0.5 * ll_aa
            sym_lls[(ra, ra)] = half_aa
            global_ll += half_aa
        for rb in ALL_ROLES[i + 1 :]:
            pair = [x for x in (raw_lls.get((ra, rb)), raw_lls.get((rb, ra))) if x is not None]
            if not pair:
                continue
            avg_ll = pair[0] if len(pair) == 1 else 0.5 * (pair[0] + pair[1])
            sym_lls[(ra, rb)] = avg_ll
            sym_lls[(rb, ra)] = avg_ll
            global_ll += avg_ll
    return sym_lls, global_ll


def compute_role_spread_matrix(pairs_df: pd.DataFrame) -> dict[tuple[str, str], float]:
    """Compute exact symmetric, mirror-deduplicated 5x5 (role_a, role_b) spread matrix."""
    if pairs_df.empty or "role_a" not in pairs_df.columns or "role_b" not in pairs_df.columns:
        return {(ra, rb): 0.008 for ra in ALL_ROLES for rb in ALL_ROLES}
    raw_lls: dict[tuple[str, str], np.ndarray] = {}
    for ra in ALL_ROLES:
        for rb in ALL_ROLES:
            ll_cell = _cell_reml_ll(pairs_df[(pairs_df["role_a"] == ra) & (pairs_df["role_b"] == rb)])
            if ll_cell is not None:
                raw_lls[(ra, rb)] = ll_cell
    sym_lls, global_ll = _symmetrize_cell_lls(raw_lls)
    global_var = _map_param_from_ll(global_ll, _LOG_TAU2_GRID, math.log(0.008**2), _MATRIX_GLOBAL_PRIOR_SD)
    log_global = math.log(max(global_var, 1e-6))
    return {
        (ra, rb): math.sqrt(_map_param_from_ll(sym_lls[(ra, rb)], _LOG_TAU2_GRID, log_global, _MATRIX_CELL_PRIOR_SD))
        if (ra, rb) in sym_lls
        else math.sqrt(global_var)
        for ra in ALL_ROLES
        for rb in ALL_ROLES
    }


def _score_from_lambda(lam: float, scale: float = 0.25) -> float:
    """Continuous 0-100 score from pooled variance ratio lambda (lambda=1 -> 50)."""
    log_sigma_ratio = -0.5 * math.log(max(lam, 1e-6))
    return round(float(np.clip(50.0 + 50.0 * math.tanh(log_sigma_ratio / scale), 0.0, 100.0)), 1)


def _pooled_role_spreads(
    grp: pd.DataFrame,
    my_role: str,
    matrix: dict[tuple[str, str], float],
    *,
    target_roles: list[str] | None = None,
    prior_log_sd: float = _LAMBDA_PRIOR_LOG_SD,
) -> tuple[float, dict[str, float], list[float]]:
    """Estimate one pooled variance ratio lambda_c across roles, then refine per-role display."""
    roles = target_roles or ALL_ROLES
    total_ll = np.zeros_like(_LAMBDA_GRID)
    role_frames: dict[str, pd.DataFrame] = {}
    has_data = False
    for role in roles:
        prior_var = matrix.get((my_role, role), 0.008) ** 2
        r_grp = grp[grp["role_b"] == role]
        role_frames[role] = r_grp
        if not r_grp.empty:
            ll_lam = _frame_reml_ll(r_grp, _LAMBDA_GRID * prior_var)
            if ll_lam is not None:
                total_ll += ll_lam
                has_data = True
    lam = _map_param_from_ll(total_ll, _LOG_LAMBDA_GRID, 0.0, prior_log_sd) if has_data else 1.0
    role_spreads: dict[str, float] = {}
    sigmas: list[float] = []
    for role in roles:
        anchored_var = lam * (matrix.get((my_role, role), 0.008) ** 2)
        r_grp = role_frames[role]
        ll_r = _frame_reml_ll(r_grp) if not r_grp.empty else None
        var_r = (
            _map_param_from_ll(ll_r, _LOG_TAU2_GRID, math.log(max(anchored_var, 1e-6)), 0.45)
            if ll_r is not None
            else anchored_var
        )
        sigma = math.sqrt(var_r)
        role_spreads[role] = round(sigma * 100.0, 2)
        sigmas.append(sigma)
    return lam, role_spreads, sigmas


def compute_synergy_team_fit(
    synergy_df: pd.DataFrame,
    synergy_role_matrix: dict[tuple[str, str], float] | None = None,
) -> dict[int, float]:
    """Role-aware pooled-REML synergy Team Fit (0-100 continuous around role baseline)."""
    if synergy_df.empty:
        return {}
    syn_matrix = synergy_role_matrix or compute_role_spread_matrix(synergy_df)
    out: dict[int, float] = {}
    for cid, grp in synergy_df.groupby("champ_a"):
        cid_i = int(cid)
        if "role_a" in grp.columns:
            role_totals = grp.groupby("role_a")["games"].sum()
            my_role = str(role_totals.idxmax()).upper() if not role_totals.empty else "MID"
            role_grp = grp[grp["role_a"].str.upper() == my_role]
        else:
            my_role = "MID"
            role_grp = grp
        total_games = float(role_grp["games"].sum())
        if (total_games / 4.0) < 50.0:
            out[cid_i] = 50.0
            continue
        ally_roles = [r for r in ALL_ROLES if r != my_role]
        lam, _, _ = _pooled_role_spreads(role_grp, my_role, syn_matrix, target_roles=ally_roles, prior_log_sd=_LAMBDA_PRIOR_LOG_SD)
        out[cid_i] = _score_from_lambda(lam)
    return out


def _role_blind_entry(
    role_grp: pd.DataFrame,
    role_name: str,
    matrix: dict[tuple[str, str], float],
    counter_threshold: float,
) -> dict[str, Any]:
    total_games = float(role_grp["games"].sum())
    lam, role_spreads, _ = _pooled_role_spreads(role_grp, role_name, matrix)
    baseline = math.sqrt(sum(matrix.get((role_name, r), 0.008) ** 2 for r in ALL_ROLES))
    sigma_total = math.sqrt(lam) * baseline
    if (total_games / 5.0) >= 50.0:
        return {
            "blindability": _score_from_lambda(lam),
            "counter_risk_pct": round(float(norm.cdf(-counter_threshold / max(sigma_total, 1e-6))) * 100.0, 1),
            "true_spread_pct": round(sigma_total * 100.0, 2),
            "role_spreads": role_spreads,
        }
    return {
        "blindability": None,
        "counter_risk_pct": None,
        "true_spread_pct": None,
        "role_spreads": role_spreads,
    }


def compute_blindability_details(
    counters_all_roles_df: pd.DataFrame,
    counter_threshold: float = 0.03,
    role_spread_matrix: dict[tuple[str, str], float] | None = None,
) -> dict[int, dict[str, Any]]:
    """Compute pooled-REML 5-role draft spread & per-role blindability per champion."""
    if counters_all_roles_df.empty:
        return {}
    matrix = role_spread_matrix or compute_role_spread_matrix(counters_all_roles_df)
    out: dict[int, dict[str, Any]] = {}

    for cid, grp in counters_all_roles_df.groupby("champ_a"):
        cid_i = int(cid)
        by_role: dict[str, dict[str, Any]] = {}
        role_spreads_by_role: dict[str, dict[str, float]] = {}
        if "role_a" in grp.columns:
            role_totals = grp.groupby("role_a")["games"].sum()
            my_role = str(role_totals.idxmax()).upper() if not role_totals.empty else "MID"
            for ra, ra_grp in grp.groupby(grp["role_a"].str.upper()):
                ra_str = str(ra).upper()
                entry = _role_blind_entry(ra_grp, ra_str, matrix, counter_threshold)
                by_role[ra_str] = entry
                role_spreads_by_role[ra_str] = entry["role_spreads"]
        else:
            my_role = "MID"
            entry = _role_blind_entry(grp, my_role, matrix, counter_threshold)
            by_role[my_role] = entry
            role_spreads_by_role[my_role] = entry["role_spreads"]

        primary = by_role[my_role]
        out[cid_i] = {
            **primary,
            "role_spreads_by_role": role_spreads_by_role,
            "by_role": by_role,
        }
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


def format_offlane_counters_by_role(
    counters_all: pd.DataFrame,
    champion_id: int,
    my_role: str,
    limit_per_sort: int = 12,
) -> list[dict[str, Any]]:
    """Return Lolalytics-style off-lane counter rows for every enemy role except my_role."""
    role_key = my_role.upper()
    if counters_all.empty or "role_a" not in counters_all.columns or "role_b" not in counters_all.columns:
        return []
    base = counters_all[
        (counters_all["champ_a"] == champion_id)
        & (counters_all["role_a"].str.upper() == role_key)
        & (counters_all["role_b"].str.upper() != role_key)
    ]
    out: list[dict[str, Any]] = []
    for enemy_role in ALL_ROLES:
        if enemy_role == role_key:
            continue
        sub = base[base["role_b"].str.upper() == enemy_role]
        if sub.empty:
            out.append({"role": enemy_role, "matchups": []})
            continue
        qualified = sub[sub["games"] >= 10]
        pool = qualified if len(qualified) >= 6 else sub
        worst = pool.sort_values("shrunk_delta", ascending=True).head(limit_per_sort)
        best = pool.sort_values("shrunk_delta", ascending=False).head(limit_per_sort)
        played = pool.sort_values("games", ascending=False).head(limit_per_sort)
        combined = pd.concat([worst, best, played], ignore_index=True).drop_duplicates(subset=["champ_b"])
        matchups: list[dict[str, Any]] = []
        for _, r in combined.iterrows():
            cid = int(r["champ_b"])
            meta = ddragon.get_champion(cid)
            matchups.append({
                "champion_id": cid,
                "name": meta["name"],
                "icon_url": meta["icon_url"],
                "games": int(r["games"]),
                "win_rate": round(float(r["raw_wr"]) * 100.0, 2),
                "expected_wr": round(float(r["expected_wr"]) * 100.0, 2),
                "raw_delta": round(float(r["raw_delta"]) * 100.0, 2),
                "delta": round(float(r["shrunk_delta"]) * 100.0, 2),
            })
        out.append({"role": enemy_role, "matchups": matchups})
    return out
