"""Regularized Synergy/Counter interaction models + MachineLoLing Blindability.

Implements Joseph Zinski's exact formulas from videos 3t5dEYyLua0 & j7tOMY-HAsk:
  1. Odds-Ratio Expected Win Rate Normalization:
       O(p) = p / (1 - p)
       Counter:  O_exp = O(p_A) / O(p_B),  p_exp = O_exp / (1 + O_exp)
       Synergy:  O_exp = O(p_A) * O(p_B),  p_exp = O_exp / (1 + O_exp)
  2. Binomial Noise-Corrected True Spread (σ_true):
       σ_true^2 = max(0, sum_j w_j (δ_j - δ_bar)^2 - sum_j w_j * p_j(1 - p_j)/n_j)
  3. 5-Role Cross-Lane Counter Risk:
       p_counter,r = Φ(-0.02 / σ_true,r)
       P(countered) = 1 - Π_{r=1..5} (1 - p_counter,r)^{N_r}
     where N_r is average opponent champion pool size per role.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import norm

from app.ddragon import ddragon

# Average opponent champion pool size covering 80% mastery (MachineLoLing 3t5dEYyLua0 / j7tOMY-HAsk)
ROLE_POOL_SIZES: dict[str, int] = {
    "TOP": 6,
    "JUNGLE": 6,
    "MID": 7,
    "BOT": 5,
    "SUPPORT": 7,
}
ALL_ROLES = ["TOP", "JUNGLE", "MID", "BOT", "SUPPORT"]


def _odds(p: np.ndarray | float) -> np.ndarray | float:
    p_clip = np.clip(p, 0.05, 0.95)
    return p_clip / (1.0 - p_clip)


def _from_odds(o: np.ndarray | float) -> np.ndarray | float:
    o_clip = np.clip(o, 0.02, 50.0)
    return o_clip / (1.0 + o_clip)


def _base_champ_stats(participants_df: pd.DataFrame) -> tuple[dict[int, float], dict[int, str], float]:
    if participants_df.empty:
        return {}, {}, 0.5
    global_wr = float(participants_df["win"].astype(float).mean())
    g = participants_df.groupby("champion_id", as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
    wr_map = {
        int(r["champion_id"]): float(r["wins"] + 25.0 * global_wr) / float(r["games"] + 25.0)
        for _, r in g.iterrows()
    }
    rm = (
        participants_df.groupby(["champion_id", "role"], as_index=False)["win"]
        .count()
        .sort_values("win", ascending=False)
        .drop_duplicates("champion_id")
    )
    role_map = {int(r["champion_id"]): str(r["role"]) for _, r in rm.iterrows()}
    return wr_map, role_map, global_wr


def compute_regularized_pairs(
    pair_df: pd.DataFrame,
    participants_df: pd.DataFrame,
    relation: str,
    prior_weight: float = 45.0,
    min_games: int = 10,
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
        df["role_a"] = "MID"
        df["role_b"] = "MID"

    if same_role_only:
        df = df[df["role_a"] == df["role_b"]]

    df = df.groupby(["champ_a", "role_a", "champ_b", "role_b"], as_index=False).agg(
        games=("games", "sum"),
        wins=("wins", "sum"),
    )
    df = df[df["champ_a"] != df["champ_b"]]
    df = df[df["games"] >= min_games]
    if df.empty:
        return pd.DataFrame(columns=cols)

    wr_map, _, global_wr = _base_champ_stats(participants_df)
    p_a = df["champ_a"].map(lambda c: wr_map.get(int(c), global_wr)).astype(float).values
    p_b = df["champ_b"].map(lambda c: wr_map.get(int(c), global_wr)).astype(float).values

    # MachineLoLing Odds-Ratio Expected Win Rate
    o_a = _odds(p_a)
    o_b = _odds(p_b)
    if relation == "synergy":
        exp_wr = _from_odds(o_a * o_b)
    else:
        exp_wr = _from_odds(o_a / o_b)

    raw_wr = df["wins"].astype(float).values / np.maximum(df["games"].astype(float).values, 1.0)
    raw_delta = raw_wr - exp_wr
    shrink_factor = df["games"].astype(float).values / (df["games"].astype(float).values + prior_weight)
    shrunk_delta = shrink_factor * raw_delta

    df["raw_wr"] = raw_wr
    df["expected_wr"] = exp_wr
    df["raw_delta"] = raw_delta
    df["shrunk_delta"] = shrunk_delta
    return df[cols].reset_index(drop=True)


def _true_spread_from_frame(grp: pd.DataFrame) -> float:
    """Noise-corrected True Spread σ_true (binomial variance subtraction)."""
    if len(grp) < 2:
        return 0.0
    deltas = grp["raw_delta"].values.astype(float)
    probs = np.clip(grp["raw_wr"].values.astype(float), 0.02, 0.98)
    ns = np.maximum(grp["games"].values.astype(float), 1.0)
    w = ns / np.maximum(ns.sum(), 1.0)

    mean_d = float(np.sum(w * deltas))
    var_obs = float(np.sum(w * (deltas - mean_d) ** 2))
    var_noise = float(np.sum(w * (probs * (1.0 - probs) / ns)))
    var_true = max(0.0, var_obs - var_noise)
    return float(np.sqrt(var_true))


def compute_blindability_details(counters_all_roles_df: pd.DataFrame) -> dict[int, dict[str, Any]]:
    """Compute MachineLoLing's full Blindability profile per champion:

      - true_spread_pct: noise-corrected σ_true across all opposing matchups (%)
      - counter_risk_pct: 5-role probability of facing >=1 counter (>2% below expected)
      - blindability: 100 - counter_risk_pct (0..100, higher = safer blind pick)
      - role_spreads: dict mapping each opposing role -> true spread %
    """
    if counters_all_roles_df.empty:
        return {}

    out: dict[int, dict[str, Any]] = {}
    for cid, grp in counters_all_roles_df.groupby("champ_a"):
        cid_i = int(cid)
        role_spreads: dict[str, float] = {}
        p_not_countered_total = 1.0
        weighted_spreads = []

        for r in ALL_ROLES:
            r_grp = grp[grp["role_b"] == r] if "role_b" in grp.columns else grp
            if r_grp.empty or len(r_grp) < 2:
                role_spreads[r] = 0.0
                continue
            sigma = _true_spread_from_frame(r_grp)
            role_spreads[r] = round(sigma * 100.0, 2)
            weighted_spreads.append(sigma)
            if sigma > 0.0005:
                # Probability a random opponent pick in role r counters by >= 2%
                p_ctr_r = float(norm.cdf(-0.02 / sigma))
                pool_n = ROLE_POOL_SIZES.get(r, 6)
                p_not_countered_total *= (1.0 - p_ctr_r) ** pool_n

        counter_risk_pct = (1.0 - p_not_countered_total) * 100.0
        overall_sigma = float(np.sqrt(np.mean([s ** 2 for s in weighted_spreads]))) if weighted_spreads else 0.0
        out[cid_i] = {
            "true_spread_pct": round(overall_sigma * 100.0, 2),
            "counter_risk_pct": round(float(np.clip(counter_risk_pct, 0.0, 99.9)), 1),
            "blindability": round(float(np.clip(100.0 - counter_risk_pct, 0.1, 100.0)), 1),
            "role_spreads": role_spreads,
        }
    return out


def compute_blindability_scores(counters_df: pd.DataFrame) -> dict[int, float]:
    details = compute_blindability_details(counters_df)
    return {cid: d["blindability"] for cid, d in details.items()}


def format_champion_pairs(
    df: pd.DataFrame,
    champion_id: int,
    limit: int = 8,
    same_role_only: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if df.empty:
        return [], []
    sub = df[df["champ_a"] == champion_id].copy()
    if same_role_only and "role_a" in sub.columns and "role_b" in sub.columns:
        sub = sub[sub["role_a"] == sub["role_b"]]
    if sub.empty:
        return [], []

    # Collapse if multiple roles exist for the same champ_b
    sub = sub.groupby("champ_b", as_index=False).agg(
        games=("games", "sum"),
        wins=("wins", "sum"),
        expected_wr=("expected_wr", "mean"),
        shrunk_delta=("shrunk_delta", "mean"),
        raw_delta=("raw_delta", "mean"),
    )
    sub["raw_wr"] = sub["wins"] / np.maximum(sub["games"], 1)

    def _to_list(frame: pd.DataFrame) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for _, r in frame.iterrows():
            other_id = int(r["champ_b"])
            meta = ddragon.get_champion(other_id)
            out.append({
                "champion_id": other_id,
                "name": meta["name"],
                "icon_url": meta["icon_url"],
                "games": int(r["games"]),
                "win_rate": round(float(r["raw_wr"]) * 100.0, 2),
                "expected_wr": round(float(r["expected_wr"]) * 100.0, 2),
                "raw_delta": round(float(r["raw_delta"]) * 100.0, 2),
                "delta": round(float(r["shrunk_delta"]) * 100.0, 2),
            })
        return out

    best_df = sub[sub["shrunk_delta"] > 0].sort_values("shrunk_delta", ascending=False).head(limit)
    worst_df = sub[sub["shrunk_delta"] < 0].sort_values("shrunk_delta", ascending=True).head(limit)
    return _to_list(best_df), _to_list(worst_df)
