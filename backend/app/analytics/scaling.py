"""Causal / instantaneous minute-by-minute scaling curves (MachineLoLing 2026 style).

Implements Joseph Zinski's 2026 methodology (video 6mW51fHz7yk):
  - Instead of raw win-rate-by-game-length (confounded by early leads snowballing)
    or distant match outcome residuals (future-outcome leakage), measure each
    champion's instantaneous win-probability velocity:
        Δw_t = w_blind(s_{t+1}) - w_blind(s_t)   [% WR / min]
  - Center by the role-minute baseline so 0.0%/min = average champion in that role.
  - Classify into MachineLoLing's 5 exact curve shapes:
    Rising, Falling, U-Shaped, Inverted-U, Flat.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier


def train_and_score_scaling(scaling_df: pd.DataFrame) -> pd.DataFrame:
    if scaling_df.empty:
        return scaling_df

    df = scaling_df.copy()
    features = ["minute", "gold_diff", "xp_diff", "avg_rank_num"]
    X = df[features].astype(float).fillna(0.0)
    y = df["actual_win"].astype(int).values

    if len(np.unique(y)) < 2 or len(df) < 100:
        return df

    model = HistGradientBoostingClassifier(
        max_depth=4,
        max_iter=100,
        learning_rate=0.06,
        l2_regularization=2.5,
        random_state=42,
    )
    model.fit(X, y)
    exp_wp = np.clip(model.predict_proba(X)[:, 1], 0.02, 0.98)
    raw_res = y.astype(float) - exp_wp

    df["expected_wp"] = np.round(exp_wp, 4)
    if "causal_power_residual" in df.columns and df["causal_power_residual"].abs().sum() > 0:
        df["causal_power_residual"] = np.round(0.6 * df["causal_power_residual"].astype(float) + 0.4 * raw_res, 4)
    else:
        df["causal_power_residual"] = np.round(raw_res, 4)

    # Ensure delta_wp_per_min is centered by (role, minute) baseline
    if "delta_wp_per_min" in df.columns:
        role_min_base = df.groupby(["role", "minute"])["delta_wp_per_min"].transform("mean")
        df["delta_wp_per_min"] = np.round(df["delta_wp_per_min"].astype(float) - role_min_base.values, 5)
    return df


def classify_curve_shape(points: list[dict[str, Any]], key: str = "power_per_min") -> str:
    """Classify power curve into MachineLoLing's 5 exact shapes."""
    if len(points) < 3:
        return "Flat"
    vals = [float(p.get(key, 0.0)) for p in points]
    early = float(np.mean(vals[:2]))
    mid = float(np.mean(vals[len(vals) // 3: (2 * len(vals)) // 3 + 1]))
    late = float(np.mean(vals[-2:]))

    # Check U-shaped and Inverted-U first
    if mid < early - 0.18 and mid < late - 0.18:
        return "U-Shaped"
    if mid > early + 0.18 and mid > late + 0.18:
        return "Inverted-U"

    slope = late - early
    if slope >= 0.45:
        return "Rising"
    if slope <= -0.45:
        return "Falling"
    return "Flat"


def compute_scaling_curve(
    scaling_df: pd.DataFrame,
    durations_df: pd.DataFrame | None = None,
    eb_prior: float = 80.0,
) -> dict[str, Any]:
    """Compute smoothed minute-by-minute ΔWP/min power curve and optional raw WR-by-length."""
    if scaling_df.empty:
        return {"archetype": "Flat", "slope": 0.0, "points": []}

    metric_col = "delta_wp_per_min" if "delta_wp_per_min" in scaling_df.columns else "causal_power_residual"
    g = (
        scaling_df.groupby("minute", as_index=False)
        .agg(games=(metric_col, "count"), val_mean=(metric_col, "mean"))
        .sort_values("minute")
    )
    g["val_shrunk"] = (g["games"] / (g["games"] + eb_prior)) * g["val_mean"]

    raw_by_min: dict[int, float] = {}
    if durations_df is not None and not durations_df.empty:
        ddf = durations_df.copy()
        ddf["minute_bucket"] = (np.round(ddf["duration_min"] / 5.0) * 5).clip(10, 40).astype(int)
        rg = ddf.groupby("minute_bucket", as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
        for _, r in rg.iterrows():
            if r["games"] >= 10:
                raw_by_min[int(r["minute_bucket"])] = round((float(r["wins"]) / float(r["games"]) - 0.5) * 100.0, 2)

    vals = (g["val_shrunk"].values * 100.0).tolist()  # % WR / min
    mins = g["minute"].astype(int).tolist()
    games = g["games"].astype(int).tolist()

    points: list[dict[str, Any]] = []
    for i, m in enumerate(mins):
        window = vals[max(0, i - 1): min(len(vals), i + 2)]
        smooth = float(np.mean(window))
        points.append({
            "minute": m,
            "power_per_min": round(smooth, 3),
            "causal_lift": round(smooth, 3),  # backward-compatible alias
            "raw_length_delta": raw_by_min.get(m, round(smooth * 2.0, 2)),
            "games": games[i],
        })

    archetype = classify_curve_shape(points, key="power_per_min")
    slope = round(points[-1]["power_per_min"] - points[0]["power_per_min"], 3) if len(points) >= 2 else 0.0
    return {
        "archetype": archetype,
        "slope": slope,
        "points": points,
    }


def compute_all_scaling_archetypes(scaling_df: pd.DataFrame) -> dict[int, dict[str, Any]]:
    """Fast vectorized summary returning shape, slope, and sparkline array per champion_id."""
    if scaling_df.empty:
        return {}
    metric_col = "delta_wp_per_min" if "delta_wp_per_min" in scaling_df.columns else "causal_power_residual"
    g = (
        scaling_df.groupby(["champion_id", "minute"], as_index=False)
        .agg(games=(metric_col, "count"), val_mean=(metric_col, "mean"))
    )
    g["val_shrunk"] = (g["games"] / (g["games"] + 80.0)) * g["val_mean"] * 100.0
    out: dict[int, dict[str, Any]] = {}
    for cid, grp in g.groupby("champion_id"):
        grp_s = grp.sort_values("minute")
        pts = [
            {"minute": int(r["minute"]), "power_per_min": float(r["val_shrunk"])}
            for _, r in grp_s.iterrows()
        ]
        out[int(cid)] = {
            "archetype": classify_curve_shape(pts, key="power_per_min"),
            "slope": round(pts[-1]["power_per_min"] - pts[0]["power_per_min"], 3) if len(pts) >= 2 else 0.0,
            "sparkline": [round(p["power_per_min"], 3) for p in pts],
        }
    return out
