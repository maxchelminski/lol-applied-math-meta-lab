"""Instantaneous scaling curves (MachineLoLing 2026 style).

Computes out-of-fold blind win-probability velocity:
    Δw_t = (w_blind(s_{t+1}) - w_blind(s_t)) / Δt   [% WR / min]
Centered by (role, minute) baseline so 0.0%/min = average champion in that role.
Also supports grouping the already-debiased Δw_t by champion level (Lv 1–18).
"""

from __future__ import annotations

import zlib
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupKFold

SCALING_FEATURES = [
    "minute",
    "gold_diff",
    "xp_diff",
    "avg_rank_num",
    "turret_diff",
    "dragon_diff",
    "baron_diff",
    "grub_diff",
]


def _build_scaling_features(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    for col in SCALING_FEATURES:
        out[col] = df[col].astype(float).fillna(0.0) if col in df.columns else 0.0
    return out


def _predict_oof_state_wp(df: pd.DataFrame) -> np.ndarray:
    """Fit blind state WP on 1 row per (match_id, minute) via GroupKFold for antisymmetry."""
    # Deduplicate to 1 canonical perspective per (match_id, minute)
    canon = df.drop_duplicates(subset=["match_id", "minute"]).reset_index(drop=True)
    X_c = _build_scaling_features(canon)
    y_c = canon["actual_win"].astype(int).to_numpy()
    groups = canon["match_id"].astype(str).to_numpy()
    n_matches = len(np.unique(groups))

    wp_c = np.full(len(canon), 0.5, dtype=float)
    n_splits = min(5, n_matches)
    if n_splits >= 2 and len(np.unique(y_c)) >= 2:
        gkf = GroupKFold(n_splits=n_splits)
        for tr_idx, va_idx in gkf.split(X_c, y_c, groups):
            if len(np.unique(y_c[tr_idx])) < 2:
                continue
            model = HistGradientBoostingClassifier(
                max_depth=4,
                max_iter=100,
                learning_rate=0.06,
                l2_regularization=2.5,
                random_state=42,
            )
            model.fit(X_c.iloc[tr_idx], y_c[tr_idx])
            wp_c[va_idx] = np.clip(model.predict_proba(X_c.iloc[va_idx])[:, 1], 0.02, 0.98)
    elif len(np.unique(y_c)) >= 2:
        model = HistGradientBoostingClassifier(max_depth=4, max_iter=80, learning_rate=0.06, l2_regularization=2.5, random_state=42)
        model.fit(X_c, y_c)
        wp_c = np.clip(model.predict_proba(X_c)[:, 1], 0.02, 0.98)

    # Map back antisymmetrically: same sign as canonical row gets wp_c, opposite side gets 1 - wp_c
    canon_map = canon[["match_id", "minute", "gold_diff"]].copy()
    canon_map["_canon_wp"] = wp_c
    canon_map["_canon_win"] = y_c
    merged = df[["match_id", "minute", "actual_win"]].merge(canon_map, on=["match_id", "minute"], how="left")
    same_team = merged["actual_win"].astype(int).to_numpy() == merged["_canon_win"].fillna(0).astype(int).to_numpy()
    c_wp = merged["_canon_wp"].fillna(0.5).to_numpy(dtype=float)
    return np.asarray(np.where(same_team, c_wp, 1.0 - c_wp), dtype=float)


def _match_fold(match_ids: pd.Series, n_folds: int = 5) -> np.ndarray:
    return np.array([zlib.crc32(str(m).encode("utf-8")) % n_folds for m in match_ids], dtype=int)


def _predict_antisymmetric_oof(df: pd.DataFrame, models: list[HistGradientBoostingClassifier]) -> np.ndarray:
    canon = df.drop_duplicates(subset=["match_id", "minute"]).reset_index(drop=True)
    X_c = _build_scaling_features(canon)
    folds = _match_fold(canon["match_id"], len(models))
    wp_c = np.full(len(canon), 0.5, dtype=float)
    for k, model in enumerate(models):
        mask = folds == k
        if np.any(mask):
            wp_c[mask] = np.clip(model.predict_proba(X_c.iloc[mask])[:, 1], 0.02, 0.98)
    canon_map = canon[["match_id", "minute"]].copy()
    canon_map["_canon_wp"] = wp_c
    canon_map["_canon_win"] = canon["actual_win"].astype(int).to_numpy()
    merged = df[["match_id", "minute", "actual_win"]].merge(canon_map, on=["match_id", "minute"], how="left")
    same_team = merged["actual_win"].astype(int).to_numpy() == merged["_canon_win"].fillna(0).astype(int).to_numpy()
    c_wp = merged["_canon_wp"].fillna(0.5).to_numpy(dtype=float)
    return np.asarray(np.where(same_team, c_wp, 1.0 - c_wp), dtype=float)


def _compute_raw_velocity(df: pd.DataFrame) -> tuple[np.ndarray, pd.Series]:
    grp = df.groupby(["match_id", "champion_id", "role"])
    next_wp = grp["wp_t"].shift(-1)
    next_min = grp["minute"].shift(-1)
    has_next = next_wp.notna() & next_min.notna()
    actual_win = df["actual_win"].astype(float)
    wp_next = np.where(has_next, next_wp.fillna(actual_win), actual_win)
    dt_min = np.where(has_next, (next_min.fillna(df["minute"]) - df["minute"]).clip(lower=1.0), 2.0)
    raw_vel = np.clip((wp_next - df["wp_t"]) / dt_min, -0.15, 0.15)
    return wp_next, pd.Series(raw_vel, index=df.index)


def fit_scaling_oof_models(
    sample_df: pd.DataFrame,
    n_folds: int = 5,
) -> tuple[list[HistGradientBoostingClassifier], dict[tuple[str, int], float]]:
    """Fit n_folds team-state WP models & global (role, minute) baseline velocities."""
    if sample_df.empty:
        return [], {}
    canon = sample_df.drop_duplicates(subset=["match_id", "minute"]).reset_index(drop=True)
    y_c = canon["actual_win"].astype(int).to_numpy()
    if len(np.unique(y_c)) < 2 or len(canon) < 100:
        return [], {}
    X_c = _build_scaling_features(canon)
    folds = _match_fold(canon["match_id"], n_folds)
    models: list[HistGradientBoostingClassifier] = []
    for k in range(n_folds):
        tr_idx = np.where(folds != k)[0]
        if len(tr_idx) == 0 or len(np.unique(y_c[tr_idx])) < 2:
            tr_idx = np.arange(len(canon))
        model = HistGradientBoostingClassifier(
            max_depth=4,
            max_iter=100,
            learning_rate=0.06,
            l2_regularization=2.5,
            random_state=42 + k,
        )
        model.fit(X_c.iloc[tr_idx], y_c[tr_idx])
        models.append(model)
    scored = score_scaling_oof(sample_df.copy(), models, baselines={})
    base_df = scored.groupby(["role", "minute"], as_index=False)["delta_wp_per_min"].mean()
    baselines = {(str(r["role"]), int(r["minute"])): float(r["delta_wp_per_min"]) for _, r in base_df.iterrows()}
    return models, baselines


def score_scaling_oof(
    df: pd.DataFrame,
    models: list[HistGradientBoostingClassifier],
    baselines: dict[tuple[str, int], float],
) -> pd.DataFrame:
    """Score one partition strictly out-of-fold with martingale terminal transition."""
    if df.empty or not models:
        return df
    wp_t = _predict_antisymmetric_oof(df, models)
    y = df["actual_win"].astype(int).to_numpy()
    df["expected_wp"] = np.round(wp_t, 4)
    df["wp_t"] = np.round(wp_t, 4)
    df["causal_power_residual"] = np.round(y.astype(float) - wp_t, 4)
    df = df.sort_values(["match_id", "champion_id", "role", "minute"]).reset_index(drop=True)
    wp_next, vel_series = _compute_raw_velocity(df)
    df["wp_t_plus_1"] = np.round(wp_next, 4)
    if baselines:
        role_base = np.array(
            [baselines.get((str(r), int(m)), 0.0) for r, m in zip(df["role"], df["minute"], strict=False)],
            dtype=float,
        )
        df["delta_wp_per_min"] = np.round(vel_series.to_numpy(dtype=float) - role_base, 5)
    else:
        df["delta_wp_per_min"] = np.round(vel_series.to_numpy(dtype=float), 5)
    return df


def train_and_score_scaling(scaling_df: pd.DataFrame) -> pd.DataFrame:
    """Score leak-free ΔWP/min with martingale terminal transition to actual_win."""
    if scaling_df.empty:
        return scaling_df

    df = scaling_df.reset_index(drop=True).copy()
    y = df["actual_win"].astype(int).to_numpy()
    if len(np.unique(y)) < 2 or len(df) < 100:
        return df

    wp_t = _predict_oof_state_wp(df)
    df["expected_wp"] = np.round(wp_t, 4)
    df["wp_t"] = np.round(wp_t, 4)
    df["causal_power_residual"] = np.round(y.astype(float) - wp_t, 4)

    df = df.sort_values(["match_id", "champion_id", "role", "minute"]).reset_index(drop=True)
    wp_next, vel_series = _compute_raw_velocity(df)
    df["wp_t_plus_1"] = np.round(wp_next, 4)
    role_min_base = vel_series.groupby([df["role"], df["minute"]]).transform("mean")
    df["delta_wp_per_min"] = np.round(vel_series - role_min_base, 5)
    return df


def _weighted_tertile_mean(points: list[dict[str, Any]], key: str) -> float:
    vals = np.array([float(p.get(key, 0.0)) for p in points], dtype=float)
    weights = np.array([max(1.0, float(p.get("games", 1.0))) for p in points], dtype=float)
    return float(np.sum(vals * weights) / max(1.0, float(np.sum(weights))))


def _eb_shrink_toward_mean(games: pd.Series, val_mean: pd.Series, eb_prior: float) -> list[float]:
    """Shrink bin means toward champion's own weighted mean (prevents fake Inverted-U/U shapes)."""
    g_f = games.astype(float)
    v_f = val_mean.astype(float)
    champ_mean = float((g_f * v_f).sum() / max(1.0, float(g_f.sum())))
    shrunk = champ_mean + (g_f / (g_f + eb_prior)) * (v_f - champ_mean)
    return [float(x) for x in (shrunk * 100.0).tolist()]


def classify_curve_shape(points: list[dict[str, Any]], key: str = "power_per_min") -> str:
    """Classify power curve into 5 shapes using games-weighted early/mid/late tertiles."""
    n = len(points)
    if n < 3:
        return "Flat"
    t1 = max(1, n // 3)
    t2 = max(t1 + 1, (2 * n) // 3)
    early = _weighted_tertile_mean(points[:t1], key)
    mid = _weighted_tertile_mean(points[t1:t2], key)
    late = _weighted_tertile_mean(points[t2:], key)

    if mid < early - 0.08 and mid < late - 0.08:
        return "U-Shaped"
    if mid > early + 0.08 and mid > late + 0.08:
        return "Inverted-U"
    slope = late - early
    if slope >= 0.15:
        return "Rising"
    if slope <= -0.15:
        return "Falling"
    return "Flat"


def _smooth_series(vals: list[float]) -> list[float]:
    return [round(float(np.mean(vals[max(0, i - 1) : min(len(vals), i + 2)])), 3) for i in range(len(vals))]


def _robust_slope(points: list[dict[str, Any]], key: str = "power_per_min") -> float:
    """Games-weighted late minus early tertile delta, matching classify_curve_shape."""
    n = len(points)
    if n < 3:
        return 0.0
    t1 = max(1, n // 3)
    t2 = max(t1 + 1, (2 * n) // 3)
    early = _weighted_tertile_mean(points[:t1], key)
    late = _weighted_tertile_mean(points[t2:], key)
    return round(late - early, 3)


def _compute_level_points(scaling_df: pd.DataFrame, eb_prior: float) -> list[dict[str, Any]]:
    if "champ_level" not in scaling_df.columns:
        return []
    ldf = scaling_df[scaling_df["champ_level"].notna()].copy()
    if ldf.empty or ldf["champ_level"].nunique() < 3:
        return []
    ldf["lvl"] = ldf["champ_level"].astype(int).clip(1, 18)
    agg_spec: dict[str, tuple[str, str]] = {"games": ("delta_wp_per_min", "count"), "val_mean": ("delta_wp_per_min", "mean")}
    has_minute = "minute" in ldf.columns
    if has_minute:
        agg_spec["avg_minute"] = ("minute", "mean")
    g = ldf.groupby("lvl", as_index=False).agg(**agg_spec).sort_values("lvl")
    g = g[g["games"] >= 15]
    if g.empty:
        return []
    vals = _eb_shrink_toward_mean(g["games"], g["val_mean"], eb_prior)
    smoothed = _smooth_series(vals)
    out: list[dict[str, Any]] = []
    for i, (_, r) in enumerate(g.iterrows()):
        pt: dict[str, Any] = {"level": int(r["lvl"]), "power_per_min": smoothed[i], "games": int(r["games"])}
        if has_minute and pd.notna(r["avg_minute"]):
            pt["avg_minute"] = round(float(r["avg_minute"]), 2)
        out.append(pt)
    return out


def compute_scaling_curve(
    scaling_df: pd.DataFrame,
    durations_df: pd.DataFrame | None = None,
    eb_prior: float = 80.0,
) -> dict[str, Any]:
    """Compute smoothed minute-by-minute and level-by-level ΔWP/min power curve."""
    if scaling_df.empty:
        return {"archetype": "Flat", "slope": 0.0, "points": [], "level_points": []}

    valid = scaling_df[scaling_df["delta_wp_per_min"] != 0.0]
    src = valid if not valid.empty else scaling_df
    has_level = "champ_level" in src.columns
    agg_spec: dict[str, tuple[str, str]] = {"games": ("delta_wp_per_min", "count"), "val_mean": ("delta_wp_per_min", "mean")}
    if has_level:
        agg_spec["avg_level"] = ("champ_level", "mean")
    g = src.groupby("minute", as_index=False).agg(**agg_spec).sort_values("minute")
    vals = _eb_shrink_toward_mean(g["games"], g["val_mean"], eb_prior)
    smoothed = _smooth_series(vals)

    raw_by_min: dict[int, float] = {}
    if durations_df is not None and not durations_df.empty:
        ddf = durations_df.copy()
        ddf["minute_bucket"] = (np.round(ddf["duration_min"] / 5.0) * 5).clip(10, 40).astype(int)
        rg = ddf.groupby("minute_bucket", as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
        for _, r in rg.iterrows():
            if r["games"] >= 10:
                raw_by_min[int(r["minute_bucket"])] = round((float(r["wins"]) / float(r["games"]) - 0.5) * 100.0, 2)

    points: list[dict[str, Any]] = []
    for i, (_, r) in enumerate(g.iterrows()):
        m = int(r["minute"])
        pt: dict[str, Any] = {
            "minute": m,
            "power_per_min": smoothed[i],
            "causal_lift": smoothed[i],
            "raw_length_delta": raw_by_min.get(m),
            "games": int(r["games"]),
        }
        if has_level and pd.notna(r["avg_level"]):
            pt["avg_level"] = round(float(r["avg_level"]), 1)
        points.append(pt)

    level_points = _compute_level_points(src, eb_prior)
    primary_pts = level_points if len(level_points) >= 3 else points
    return {
        "archetype": classify_curve_shape(primary_pts, key="power_per_min"),
        "slope": _robust_slope(primary_pts, key="power_per_min"),
        "points": points,
        "level_points": level_points,
    }


def _aggregate_level_points_from_agg(lvl_df: pd.DataFrame, eb_prior: float) -> list[dict[str, Any]]:
    if lvl_df.empty or lvl_df["lvl"].nunique() < 3:
        return []
    ldf = lvl_df.copy()
    ldf["lvl"] = ldf["lvl"].astype(int).clip(1, 18)
    ldf["_wval"] = ldf["games"].astype(float) * ldf["val_mean"].astype(float)
    has_avg_min = "avg_minute" in ldf.columns
    if has_avg_min:
        ldf["_wmin"] = ldf["games"].astype(float) * ldf["avg_minute"].astype(float)
        lg = ldf.groupby("lvl", as_index=False).agg(games=("games", "sum"), wval=("_wval", "sum"), wmin=("_wmin", "sum")).sort_values("lvl")
    else:
        lg = ldf.groupby("lvl", as_index=False).agg(games=("games", "sum"), wval=("_wval", "sum")).sort_values("lvl")
    lg = lg[lg["games"] >= 15]
    if lg.empty:
        return []
    lg["val_mean"] = lg["wval"] / lg["games"].clip(lower=1)
    lvals = _eb_shrink_toward_mean(lg["games"], lg["val_mean"], eb_prior)
    lsmoothed = _smooth_series(lvals)
    out: list[dict[str, Any]] = []
    for i, (_, r) in enumerate(lg.iterrows()):
        pt: dict[str, Any] = {"level": int(r["lvl"]), "power_per_min": lsmoothed[i], "games": int(r["games"])}
        if has_avg_min and pd.notna(r["wmin"]):
            pt["avg_minute"] = round(float(r["wmin"]) / max(1.0, float(r["games"])), 2)
        out.append(pt)
    return out


def compute_scaling_curve_from_aggs(
    min_df: pd.DataFrame,
    lvl_df: pd.DataFrame | None = None,
    dur_df: pd.DataFrame | None = None,
    eb_prior: float = 80.0,
) -> dict[str, Any]:
    """Compute smoothed minute-by-minute and level-by-level ΔWP/min curve from SQL aggregates."""
    if min_df.empty:
        return {"archetype": "Flat", "slope": 0.0, "points": [], "level_points": []}

    g = min_df.sort_values("minute")
    vals = _eb_shrink_toward_mean(g["games"], g["val_mean"], eb_prior)
    smoothed = _smooth_series(vals)

    raw_by_min: dict[int, float] = {}
    if dur_df is not None and not dur_df.empty:
        ddf = dur_df.copy()
        ddf["minute_bucket"] = ddf["minute_bucket"].astype(int).clip(10, 40)
        rg = ddf.groupby("minute_bucket", as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
        for _, r in rg.iterrows():
            if int(r["games"]) >= 10:
                raw_by_min[int(r["minute_bucket"])] = round((float(r["wins"]) / float(r["games"]) - 0.5) * 100.0, 2)

    has_avg_level = "avg_level" in g.columns
    points: list[dict[str, Any]] = []
    for i, (_, r) in enumerate(g.iterrows()):
        m = int(r["minute"])
        pt: dict[str, Any] = {
            "minute": m,
            "power_per_min": smoothed[i],
            "causal_lift": smoothed[i],
            "raw_length_delta": raw_by_min.get(m),
            "games": int(r["games"]),
        }
        if has_avg_level and pd.notna(r["avg_level"]):
            pt["avg_level"] = round(float(r["avg_level"]), 1)
        points.append(pt)

    level_points = _aggregate_level_points_from_agg(lvl_df, eb_prior) if lvl_df is not None else []
    primary_pts = level_points if len(level_points) >= 3 else points

    return {
        "archetype": classify_curve_shape(primary_pts, key="power_per_min"),
        "slope": _robust_slope(primary_pts, key="power_per_min"),
        "points": points,
        "level_points": level_points,
    }


def compute_all_scaling_archetypes(scaling_df: pd.DataFrame, eb_prior: float = 80.0) -> dict[int, dict[str, Any]]:
    """Consistent smoothed shape, robust slope, and sparkline array per champion_id."""
    if scaling_df.empty:
        return {}
    x_col = "lvl" if "lvl" in scaling_df.columns else "minute"
    if "games" in scaling_df.columns and "val_mean" in scaling_df.columns:
        tmp = scaling_df.copy()
        if x_col == "lvl":
            tmp["lvl"] = tmp["lvl"].astype(int).clip(1, 18)
        if "role" in tmp.columns or x_col == "lvl":
            tmp["_wval"] = tmp["games"].astype(float) * tmp["val_mean"].astype(float)
            g = tmp.groupby(["champion_id", x_col], as_index=False).agg(games=("games", "sum"), wval=("_wval", "sum"))
            g["val_mean"] = g["wval"] / g["games"].clip(lower=1)
        else:
            g = tmp
    else:
        valid = scaling_df[scaling_df["delta_wp_per_min"] != 0.0]
        src = (valid if not valid.empty else scaling_df).copy()
        if x_col == "lvl":
            src["lvl"] = src["lvl"].astype(int).clip(1, 18)
        g = src.groupby(["champion_id", x_col], as_index=False).agg(
            games=("delta_wp_per_min", "count"),
            val_mean=("delta_wp_per_min", "mean"),
        )
    out: dict[int, dict[str, Any]] = {}
    for cid, grp in g.groupby("champion_id"):
        if x_col == "lvl":
            filtered = grp[grp["games"] >= 15]
            if not filtered.empty:
                grp = filtered
        grp_s = grp.sort_values(x_col)
        shrunk_vals = _eb_shrink_toward_mean(grp_s["games"], grp_s["val_mean"], eb_prior)
        smoothed = _smooth_series(shrunk_vals)
        pts = [
            {x_col: int(x), "power_per_min": v, "games": int(ng)}
            for x, v, ng in zip(grp_s[x_col], smoothed, grp_s["games"], strict=False)
        ]
        out[int(cid)] = {
            "archetype": classify_curve_shape(pts, key="power_per_min"),
            "slope": _robust_slope(pts, key="power_per_min"),
            "sparkline": smoothed,
        }
    return out
