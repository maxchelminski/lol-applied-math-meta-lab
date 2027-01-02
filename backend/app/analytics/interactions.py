"""MachineLoLing Odds-Ratio Synergy, Counter, & 5-Role Blindability Engine.

Methodologies (Joseph Zinski, videos 3t5dEYyLua0 & j7tOMY-HAsk):
  - Role-conditioned Empirical Bayes base champion win rates.
  - Odds-Ratio expected win rates:
      Synergy: O_exp = (O(p_A) * O(p_B)) / O(p_global)
      Counter: O_exp = O(p_A) / O(p_B)
  - Empirical 5x5 role-pair EB shrinkage & DOF-corrected noise variance.
  - Vectorized 1D penalized REML over contiguous NumPy slices.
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
_ROLE_TO_IDX: dict[str, int] = {r: i for i, r in enumerate(ALL_ROLES)}
MIN_ROLE_GAMES_FOR_SPREAD = 40
MIN_ROLE_GAMES_FOR_BASE_WR = 15

_TAU2_GRID = np.geomspace(1e-6, 0.01, 49)
_LOG_TAU2_GRID = np.log(_TAU2_GRID)
_LAMBDA_GRID = np.geomspace(0.05, 8.0, 49)
_LOG_LAMBDA_GRID = np.log(_LAMBDA_GRID)
_MATRIX_GLOBAL_PRIOR_SD = 0.70
_MATRIX_CELL_PRIOR_SD = 0.65
_LAMBDA_PRIOR_LOG_SD = 0.50


def _odds(p: np.ndarray) -> np.ndarray:
    p_clip = np.clip(p, 0.05, 0.95)
    return np.asarray(p_clip / (1.0 - p_clip), dtype=float)


def _from_odds(o: np.ndarray) -> np.ndarray:
    o_clip = np.clip(o, 0.02, 50.0)
    return np.asarray(o_clip / (1.0 + o_clip), dtype=float)


def _roles_to_idx(series: pd.Series) -> np.ndarray:
    mapped = series.astype(str).str.upper().map(_ROLE_TO_IDX)
    return np.asarray(mapped.fillna(-1).to_numpy(dtype=np.int64), dtype=np.int64)


def _extract_reml_arrays(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Extract (games, raw_delta, noise_var) NumPy float64 arrays once per DataFrame."""
    n = df["games"].to_numpy(dtype=np.float64)
    d = df["raw_delta"].to_numpy(dtype=np.float64)
    if "noise_var" in df.columns:
        v = np.maximum(df["noise_var"].to_numpy(dtype=np.float64), 1e-8)
    else:
        p_exp = np.clip(df["expected_wr"].to_numpy(dtype=np.float64), 0.05, 0.95)
        v = (p_exp * (1.0 - p_exp)) / np.maximum(n, 1.0)
    return n, d, v


def _group_slice_bounds(keys: tuple[np.ndarray, ...]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Sort by composite integer keys and return (order, starts, ends) for contiguous slices."""
    total = len(keys[0])
    if total == 0:
        empty = np.empty(0, dtype=np.int64)
        return empty, empty, empty
    order = np.lexsort(keys[::-1])
    changed = np.zeros(total, dtype=bool)
    for k in keys:
        sk = k[order]
        changed[1:] |= sk[1:] != sk[:-1]
    starts = np.flatnonzero(np.concatenate(([True], changed[1:])))
    ends = np.concatenate((starts[1:], [total]))
    return order, starts, ends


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


def _lookup_champ_role_metric(
    champs: pd.Series,
    roles_upper: pd.Series,
    role_map: dict[tuple[int, str], float],
    champ_map: dict[int, float],
    default: float,
) -> np.ndarray:
    pair_idx = pd.MultiIndex.from_arrays([champs.astype(int), roles_upper])
    from_role = pair_idx.map(role_map)
    from_champ = champs.astype(int).map(champ_map)
    return np.asarray(
        pd.Series(from_role).fillna(from_champ.reset_index(drop=True)).fillna(default).to_numpy(dtype=np.float64),
        dtype=np.float64,
    )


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
    ra_upper = df["role_a"].astype(str).str.upper()
    rb_upper = df["role_b"].astype(str).str.upper()
    p_a = _lookup_champ_role_metric(df["champ_a"], ra_upper, role_wr, champ_wr, global_wr)
    p_b = _lookup_champ_role_metric(df["champ_b"], rb_upper, role_wr, champ_wr, global_wr)
    o_a, o_b = _odds(p_a), _odds(p_b)
    o_global = float(_odds(np.array([global_wr]))[0])
    exp_wr = _from_odds((o_a * o_b) / o_global) if relation == "synergy" else _from_odds(o_a / o_b)

    games_f = df["games"].to_numpy(dtype=np.float64)
    raw_wr = df["wins"].to_numpy(dtype=np.float64) / np.maximum(games_f, 1.0)
    raw_delta = raw_wr - exp_wr
    na = _lookup_champ_role_metric(df["champ_a"], ra_upper, role_games, champ_games, 100.0)
    nb = _lookup_champ_role_metric(df["champ_b"], rb_upper, role_games, champ_games, 100.0)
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
    prior_lookup = {
        k: float(np.clip(0.25 / max(val, 0.002) ** 2, low_cap, high_cap))
        for k, val in role_matrix.items()
    }
    default_prior = float(np.clip(0.25 / (0.008**2), low_cap, high_cap))
    eff_prior = (
        pd.MultiIndex.from_arrays([ra_upper, rb_upper])
        .map(prior_lookup)
        .to_series()
        .fillna(default_prior)
        .to_numpy(dtype=np.float64)
    )
    _ = prior_weight  # retained for signature compatibility; replaced by empirical role-pair EB prior
    df["shrunk_delta"] = (games_f / (games_f + eff_prior)) * raw_delta
    df.attrs["role_spread_matrix"] = role_matrix
    return df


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


def _slice_reml_ll(
    n: np.ndarray,
    d: np.ndarray,
    v: np.ndarray,
    tau2_grid: np.ndarray | None = None,
) -> np.ndarray | None:
    if len(d) < 2 or float(np.sum(n)) < MIN_ROLE_GAMES_FOR_SPREAD:
        return None
    return _reml_loglik_grid(d, v, tau2_grid)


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

    ra_idx = _roles_to_idx(pairs_df["role_a"])
    rb_idx = _roles_to_idx(pairs_df["role_b"])
    valid = (ra_idx >= 0) & (rb_idx >= 0)
    if not np.any(valid):
        return {(ra, rb): 0.008 for ra in ALL_ROLES for rb in ALL_ROLES}

    n_all, d_all, v_all = _extract_reml_arrays(pairs_df)
    ra_v, rb_v = ra_idx[valid], rb_idx[valid]
    n_v, d_v, v_v = n_all[valid], d_all[valid], v_all[valid]
    ca_v = pairs_df["champ_a"].to_numpy(dtype=np.int64)[valid] if "champ_a" in pairs_df.columns else np.zeros(len(ra_v), dtype=np.int64)

    order, starts, ends = _group_slice_bounds((ra_v, rb_v, ca_v))
    ra_s, rb_s = ra_v[order], rb_v[order]
    n_s, d_s, v_s = n_v[order], d_v[order], v_v[order]

    raw_lls: dict[tuple[str, str], np.ndarray] = {}
    for s, e in zip(starts, ends, strict=False):
        ll_c = _slice_reml_ll(n_s[s:e], d_s[s:e], v_s[s:e])
        if ll_c is None:
            continue
        cell = (ALL_ROLES[int(ra_s[s])], ALL_ROLES[int(rb_s[s])])
        if cell in raw_lls:
            raw_lls[cell] += ll_c
        else:
            raw_lls[cell] = ll_c.copy()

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


def _index_champ_role_slices(
    df: pd.DataFrame,
) -> tuple[dict[int, dict[str, dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]]]], dict[int, dict[str, float]]]:
    """One-pass vectorized grouping into champ_id -> role_a -> role_b -> (n, d, v) slices."""
    ca = df["champ_a"].to_numpy(dtype=np.int64)
    ra_idx = _roles_to_idx(df["role_a"]) if "role_a" in df.columns else np.full(len(df), _ROLE_TO_IDX["MID"], dtype=np.int64)
    rb_idx = _roles_to_idx(df["role_b"]) if "role_b" in df.columns else np.full(len(df), _ROLE_TO_IDX["MID"], dtype=np.int64)
    n_all, d_all, v_all = _extract_reml_arrays(df)

    order, starts, ends = _group_slice_bounds((ca, ra_idx, rb_idx))
    ca_s, ra_s, rb_s = ca[order], ra_idx[order], rb_idx[order]
    n_s, d_s, v_s = n_all[order], d_all[order], v_all[order]

    slices: dict[int, dict[str, dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]]]] = {}
    totals: dict[int, dict[str, float]] = {}
    for s, e in zip(starts, ends, strict=False):
        cid = int(ca_s[s])
        ri, rbi = int(ra_s[s]), int(rb_s[s])
        if ri < 0 or rbi < 0:
            continue
        ra_name, rb_name = ALL_ROLES[ri], ALL_ROLES[rbi]
        n_sl = n_s[s:e]
        slices.setdefault(cid, {}).setdefault(ra_name, {})[rb_name] = (n_sl, d_s[s:e], v_s[s:e])
        totals.setdefault(cid, {})[ra_name] = totals.get(cid, {}).get(ra_name, 0.0) + float(np.sum(n_sl))
    return slices, totals


def _pooled_role_spreads_from_slices(
    role_slices: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    my_role: str,
    matrix: dict[tuple[str, str], float],
    *,
    target_roles: list[str] | None = None,
    prior_log_sd: float = _LAMBDA_PRIOR_LOG_SD,
) -> tuple[float, dict[str, float]]:
    """Estimate pooled variance ratio lambda_c across roles, then refine per-role display."""
    roles = target_roles or ALL_ROLES
    total_ll = np.zeros_like(_LAMBDA_GRID)
    has_data = False
    for role in roles:
        sl = role_slices.get(role)
        if sl is None:
            continue
        prior_var = matrix.get((my_role, role), 0.008) ** 2
        ll_lam = _slice_reml_ll(sl[0], sl[1], sl[2], _LAMBDA_GRID * prior_var)
        if ll_lam is not None:
            total_ll += ll_lam
            has_data = True
    lam = _map_param_from_ll(total_ll, _LOG_LAMBDA_GRID, 0.0, prior_log_sd) if has_data else 1.0
    role_spreads: dict[str, float] = {}
    for role in roles:
        anchored_var = lam * (matrix.get((my_role, role), 0.008) ** 2)
        sl = role_slices.get(role)
        ll_r = _slice_reml_ll(sl[0], sl[1], sl[2]) if sl is not None else None
        var_r = (
            _map_param_from_ll(ll_r, _LOG_TAU2_GRID, math.log(max(anchored_var, 1e-6)), 0.45)
            if ll_r is not None
            else anchored_var
        )
        role_spreads[role] = round(math.sqrt(var_r) * 100.0, 2)
    return lam, role_spreads


def compute_synergy_team_fit_details(
    synergy_df: pd.DataFrame,
    synergy_role_matrix: dict[tuple[str, str], float] | None = None,
) -> dict[int, dict[str, Any]]:
    """Role-aware pooled-REML synergy Team Fit (0-100) for primary role and every played role."""
    if synergy_df.empty:
        return {}
    cached_mat = synergy_df.attrs.get("role_spread_matrix")
    syn_matrix = synergy_role_matrix or (cached_mat if isinstance(cached_mat, dict) else compute_role_spread_matrix(synergy_df))
    slices, totals = _index_champ_role_slices(synergy_df)
    out: dict[int, dict[str, Any]] = {}
    for cid, role_map in slices.items():
        role_totals = totals[cid]
        my_role = max(role_totals, key=lambda r: role_totals[r]) if role_totals else "MID"
        by_role: dict[str, float] = {}
        for ra_str, rb_slices in role_map.items():
            if (role_totals.get(ra_str, 0.0) / 4.0) < 50.0:
                by_role[ra_str] = 50.0
                continue
            ally_roles = [r for r in ALL_ROLES if r != ra_str]
            lam, _ = _pooled_role_spreads_from_slices(rb_slices, ra_str, syn_matrix, target_roles=ally_roles)
            by_role[ra_str] = _score_from_lambda(lam)
        out[cid] = {"centrality": by_role.get(my_role, 50.0), "by_role": by_role}
    return out


def compute_synergy_team_fit(
    synergy_df: pd.DataFrame,
    synergy_role_matrix: dict[tuple[str, str], float] | None = None,
) -> dict[int, float]:
    """Role-aware pooled-REML synergy Team Fit (0-100 continuous around role baseline)."""
    details = compute_synergy_team_fit_details(synergy_df, synergy_role_matrix=synergy_role_matrix)
    return {cid: float(entry["centrality"]) for cid, entry in details.items()}


def _role_blind_entry(
    role_slices: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    total_games: float,
    role_name: str,
    matrix: dict[tuple[str, str], float],
    counter_threshold: float,
) -> dict[str, Any]:
    lam, role_spreads = _pooled_role_spreads_from_slices(role_slices, role_name, matrix)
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
    cached_mat = counters_all_roles_df.attrs.get("role_spread_matrix")
    matrix = role_spread_matrix or (cached_mat if isinstance(cached_mat, dict) else compute_role_spread_matrix(counters_all_roles_df))
    slices, totals = _index_champ_role_slices(counters_all_roles_df)
    out: dict[int, dict[str, Any]] = {}

    for cid, role_map in slices.items():
        role_totals = totals[cid]
        my_role = max(role_totals, key=lambda r: role_totals[r]) if role_totals else "MID"
        by_role: dict[str, dict[str, Any]] = {}
        role_spreads_by_role: dict[str, dict[str, float]] = {}
        for ra_str, rb_slices in role_map.items():
            entry = _role_blind_entry(rb_slices, role_totals.get(ra_str, 0.0), ra_str, matrix, counter_threshold)
            by_role[ra_str] = entry
            role_spreads_by_role[ra_str] = entry["role_spreads"]

        primary = by_role[my_role]
        out[cid] = {
            **primary,
            "role_spreads_by_role": role_spreads_by_role,
            "by_role": by_role,
        }
    return out


def _filter_champion_pair_rows(
    pair_df: pd.DataFrame,
    champion_id: int,
    *,
    same_role_only: bool,
    my_role: str | None,
) -> pd.DataFrame:
    sub = pair_df[pair_df["champ_a"] == champion_id].copy()
    if sub.empty or "role_a" not in sub.columns or "role_b" not in sub.columns:
        return sub
    ra = sub["role_a"].astype(str).str.upper()
    rb = sub["role_b"].astype(str).str.upper()
    role_key = my_role.upper() if my_role else None
    if role_key and role_key != "ALL":
        mask = (ra == role_key) & (rb == role_key if same_role_only else rb != role_key)
        return sub[mask].copy()
    return sub[ra == rb].copy() if same_role_only else sub


def format_champion_pairs(
    pair_df: pd.DataFrame,
    champion_id: int,
    limit: int = 8,
    same_role_only: bool = False,
    my_role: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if pair_df.empty:
        return [], []
    sub = _filter_champion_pair_rows(pair_df, champion_id, same_role_only=same_role_only, my_role=my_role)
    if sub.empty:
        return [], []

    role_by_partner: dict[int, str] = {}
    if "role_b" in sub.columns:
        top_roles = (
            sub.groupby(["champ_b", "role_b"], as_index=False)["games"]
            .sum()
            .sort_values("games", ascending=False)
            .drop_duplicates("champ_b")
        )
        role_by_partner = {int(r["champ_b"]): str(r["role_b"]).upper() for _, r in top_roles.iterrows()}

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
                "role": role_by_partner.get(cid),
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
