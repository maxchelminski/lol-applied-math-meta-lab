"""Win Probability Added (WPA) engine for items and runes.

Implements Jalovaara (2024) Master's Thesis (Aalto University / coachless.gg):
  - Eq. 2: Expected Calibration Error (ECE) with M=20 bins.
  - Eq. 3: Initial Win Probability W(d) = w(x) exposing selection / win-more bias.
  - Eq. 4: Win Probability Added ΔW(d) = y - w(x) (unclipped, out-of-fold).
  - Eq. 5-6: Mean W_X(a) and ΔW_X(a) within context set X.
  - Items are intentionally excluded from the state space X (Section 5.1).
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupKFold

from app.ddragon import ddragon

logger = logging.getLogger(__name__)

SLOT_LABELS: dict[int, str] = {
    0: "Starting",
    1: "Boots",
    2: "Item 1",
    3: "Item 2",
    4: "Item 3",
    5: "Item 4",
    6: "Item 5",
}

WPA_FEATURES = [
    "timestamp_min",
    "gold_diff",
    "xp_diff",
    "obj_diff",
    "avg_rank_num",
    "turret_diff",
    "dragon_diff",
    "baron_diff",
    "grub_diff",
    "player_gold_diff",
    "player_xp_diff",
]


def compute_ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 20) -> float:
    """Jalovaara (2024) Eq. 2: Expected Calibration Error over M equal-width bins."""
    n = len(y_true)
    if n == 0:
        return 0.0
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    bin_ids = np.digitize(y_prob, bins[1:-1], right=False)
    ece = 0.0
    for b in range(n_bins):
        mask = bin_ids == b
        cnt = int(mask.sum())
        if cnt > 0:
            ece += (cnt / n) * abs(float(y_true[mask].mean()) - float(y_prob[mask].mean()))
    return float(ece)


def _sample_one_per_match_bucket(df: pd.DataFrame, idx: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Sample at most 1 row per (match_id, 5-min bucket) to reduce autocorrelation."""
    sub = df.iloc[idx][["match_id", "timestamp_min"]].copy()
    sub["_pos"] = idx
    sub["_bucket"] = (sub["timestamp_min"].astype(float) // 5).clip(0, 8).astype(int)
    sub["_rand"] = rng.random(len(sub))
    sampled = sub.sort_values("_rand").drop_duplicates(subset=["match_id", "_bucket"])
    return np.asarray(sampled["_pos"].to_numpy(dtype=int), dtype=int)


def _build_feature_matrix(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    for col in WPA_FEATURES:
        out[col] = df[col].astype(float).fillna(0.0) if col in df.columns else 0.0
    return out


def train_and_score_item_wpa(item_events_df: pd.DataFrame) -> pd.DataFrame:
    """Train out-of-fold game-state WP model (excluding items) and score W(d), ΔW(d)."""
    if item_events_df.empty:
        return item_events_df

    df = item_events_df.reset_index(drop=True).copy()
    X = _build_feature_matrix(df)
    y = df["win"].astype(int).to_numpy()
    groups = df["match_id"].astype(str).to_numpy()
    n_matches = len(np.unique(groups))

    if len(np.unique(y)) < 2 or len(df) < 50:
        return df

    rng = np.random.default_rng(42)
    wp_before = np.full(len(df), 0.5, dtype=float)
    n_splits = min(5, n_matches)
    if n_splits >= 2:
        gkf = GroupKFold(n_splits=n_splits)
        for train_idx, val_idx in gkf.split(X, y, groups):
            sampled_tr = _sample_one_per_match_bucket(df, train_idx, rng)
            if len(np.unique(y[sampled_tr])) < 2:
                sampled_tr = train_idx
            model = HistGradientBoostingClassifier(
                max_depth=4,
                max_iter=120,
                learning_rate=0.05,
                l2_regularization=3.0,
                random_state=42,
            )
            model.fit(X.iloc[sampled_tr], y[sampled_tr])
            wp_before[val_idx] = np.clip(model.predict_proba(X.iloc[val_idx])[:, 1], 0.02, 0.98)
    else:
        model = HistGradientBoostingClassifier(max_depth=4, max_iter=100, learning_rate=0.05, l2_regularization=3.0, random_state=42)
        model.fit(X, y)
        wp_before = np.clip(model.predict_proba(X)[:, 1], 0.02, 0.98)

    acc = float(((wp_before >= 0.5) == y).mean())
    ece = compute_ece(y.astype(float), wp_before, n_bins=20)
    logger.info("WPA out-of-fold state model (%d-fold): accuracy=%.3f, ECE=%.4f (M=20 bins)", n_splits, acc, ece)

    # Jalovaara Eq. 4: unclipped ΔW(d) = y - w(x) centered per slot
    raw_wpa = y.astype(float) - wp_before
    slot_means = pd.Series(raw_wpa, index=df.index).groupby(df["slot_index"]).transform("mean").to_numpy()
    centered_wpa = raw_wpa - slot_means

    df["wp_before"] = np.round(wp_before, 4)
    df["wpa"] = np.round(centered_wpa, 4)
    df["wp_after"] = np.round(np.clip(wp_before + centered_wpa, 0.01, 0.99), 4)
    return df


def _aggregate_single_slot(
    sdf: pd.DataFrame,
    slot_idx: int,
    effective_min_games: int,
    min_pick_share: float,
    max_items_per_slot: int,
    eb_prior: float,
) -> dict[str, Any] | None:
    if sdf.empty:
        return None
    slot_total = len(sdf)
    grouped = sdf.groupby("item_id", as_index=False).agg(
        games=("wpa", "count"),
        wpa_mean=("wpa", "mean"),
        wpa_std=("wpa", "std"),
        initial_wp_mean=("wp_before", "mean"),
        wins=("win", "sum"),
    )
    grouped["pick_rate"] = grouped["games"] / max(1, slot_total)
    relevant = grouped[(grouped["games"] >= effective_min_games) & (grouped["pick_rate"] >= min_pick_share)].copy()
    if relevant.empty:
        return None

    relevant["wpa_shrunk"] = (relevant["games"] / (relevant["games"] + eb_prior)) * relevant["wpa_mean"]
    relevant["wpa_std"] = relevant["wpa_std"].fillna(0.05)
    relevant["ci95"] = 1.96 * relevant["wpa_std"] / np.sqrt(relevant["games"].clip(lower=1))
    relevant = relevant.sort_values("games", ascending=False).head(max_items_per_slot)

    items_list: list[dict[str, Any]] = []
    for _, r in relevant.iterrows():
        iid = int(r["item_id"])
        imeta = ddragon.get_item(iid)
        items_list.append({
            "item_id": iid,
            "name": imeta["name"],
            "icon_url": imeta["icon_url"],
            "games": int(r["games"]),
            "pick_rate": round(float(r["pick_rate"]) * 100.0, 2),
            "wpa": round(float(r["wpa_shrunk"]) * 100.0, 2),
            "wpa_raw": round(float(r["wpa_mean"]) * 100.0, 2),
            "initial_wp": round(float(r["initial_wp_mean"]) * 100.0, 2),
            "ci95": round(float(r["ci95"]) * 100.0, 2),
            "win_rate": round(float(r["wins"]) / max(1, int(r["games"])) * 100.0, 2),
        })
    return {
        "slot_index": slot_idx,
        "slot_label": SLOT_LABELS[slot_idx],
        "total_games": int(slot_total),
        "items": items_list,
    }


def aggregate_item_slots(
    item_events_df: pd.DataFrame,
    min_games: int = 20,
    min_pick_share: float = 0.015,
    max_items_per_slot: int = 16,
    eb_prior: float = 30.0,
) -> list[dict[str, Any]]:
    """Aggregate item events into slot rows with ΔW (WPA) and W (Initial WP)."""
    if item_events_df.empty:
        return []
    rows_out: list[dict[str, Any]] = []
    for slot_idx in sorted(SLOT_LABELS):
        eff_min = max(1, min_games if slot_idx <= 4 else max(5, min_games // 2))
        row = _aggregate_single_slot(
            item_events_df[item_events_df["slot_index"] == slot_idx],
            slot_idx,
            eff_min,
            min_pick_share,
            max_items_per_slot,
            eb_prior,
        )
        if row:
            rows_out.append(row)
    return rows_out


def aggregate_item_slots_conditioned(
    item_events_df: pd.DataFrame,
    selected: dict[int, int] | None = None,
    min_games: int = 15,
    min_pick_share: float = 0.015,
    max_items_per_slot: int = 16,
    eb_prior: float = 30.0,
) -> tuple[list[dict[str, Any]], int]:
    """Aggregate item slots conditioned ONLY on prior selected slots (sel_slot < s).

    Prevents immortal-time bias from future item selections filtering earlier slots.
    """
    if item_events_df.empty:
        return [], 0
    if not selected:
        return aggregate_item_slots(item_events_df, min_games, min_pick_share, max_items_per_slot, eb_prior), int(item_events_df["match_id"].nunique())

    slot_match_sets = {
        sel_slot: set(
            item_events_df.loc[
                (item_events_df["slot_index"] == sel_slot) & (item_events_df["item_id"] == sel_item),
                "match_id",
            ].unique().tolist()
        )
        for sel_slot, sel_item in selected.items()
    }
    full_intersection = set.intersection(*slot_match_sets.values()) if slot_match_sets else set()
    cond_min_games = max(8, min_games // 2)

    rows_out: list[dict[str, Any]] = []
    for slot_idx in sorted(SLOT_LABELS):
        sdf = item_events_df[item_events_df["slot_index"] == slot_idx]
        prior_sets = [mset for sel_slot, mset in slot_match_sets.items() if sel_slot < slot_idx]
        if prior_sets:
            allowed = set.intersection(*prior_sets)
            sdf = sdf[sdf["match_id"].isin(allowed)]
        eff_min = max(1, cond_min_games if slot_idx <= 4 else max(5, cond_min_games // 2))
        row = _aggregate_single_slot(sdf, slot_idx, eff_min, min_pick_share, max_items_per_slot, eb_prior)
        if row:
            rows_out.append(row)
    return rows_out, len(full_intersection)


def _agg_rune_column(
    df: pd.DataFrame,
    col: str,
    kind: str,
    base_wr: float,
    total: int,
    min_games: int,
    eb_prior: float,
) -> list[dict[str, Any]]:
    if col not in df.columns:
        return []
    sub = df[df[col].notna() & (df[col].astype(float) > 0)]
    if sub.empty:
        return []
    g = sub.groupby(col, as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
    g = g[g["games"] >= max(3, min_games)]
    if g.empty:
        return []
    g["pick_rate"] = g["games"] / max(1, total)
    g["wr"] = g["wins"] / g["games"]
    g["wpa"] = (g["games"] / (g["games"] + eb_prior)) * (g["wr"] - base_wr)
    g = g.sort_values("games", ascending=False).head(6)
    out: list[dict[str, Any]] = []
    for _, r in g.iterrows():
        rid = int(r[col])
        if kind == "tree":
            name, icon_url = ddragon.get_tree_name(rid), ""
        else:
            meta = ddragon.get_keystone(rid) if kind == "keystone" else ddragon.get_rune(rid)
            name, icon_url = str(meta["name"]), str(meta.get("icon_url", ""))
        out.append({
            "id": rid,
            "name": name,
            "icon_url": icon_url,
            "games": int(r["games"]),
            "pick_rate": round(float(r["pick_rate"]) * 100.0, 2),
            "wpa": round(float(r["wpa"]) * 100.0, 2),
        })
    return out


def aggregate_rune_wpa(
    participants_df: pd.DataFrame,
    min_games: int = 15,
    eb_prior: float = 40.0,
) -> dict[str, Any]:
    """Compute baseline-adjusted delta for keystones, secondary trees, minor runes, and stat shards."""
    if participants_df.empty:
        return {"keystones": [], "secondary_trees": [], "primary_minors": [], "secondary_minors": [], "stat_shards": []}

    base_wr = float(participants_df["win"].astype(float).mean())
    total = len(participants_df)

    primary_minors = [
        {"label": f"Row {idx}", "items": _agg_rune_column(participants_df, f"primary_rune_{idx}", "rune", base_wr, total, min_games, eb_prior)}
        for idx in (1, 2, 3)
    ]
    primary_minors = [g for g in primary_minors if g["items"]]

    sec_frames = [
        participants_df[[c, "win"]].rename(columns={c: "_sec_rune"})
        for c in ("secondary_rune_1", "secondary_rune_2")
        if c in participants_df.columns
    ]
    secondary_minors: list[dict[str, Any]] = []
    if sec_frames:
        sec_df = pd.concat(sec_frames, ignore_index=True)
        secondary_minors = _agg_rune_column(sec_df, "_sec_rune", "rune", base_wr, total, min_games, eb_prior)

    stat_shards = [
        {"label": label, "items": _agg_rune_column(participants_df, col, "rune", base_wr, total, min_games, eb_prior)}
        for label, col in (("Offense", "stat_offense"), ("Flex", "stat_flex"), ("Defense", "stat_defense"))
    ]
    stat_shards = [g for g in stat_shards if g["items"]]

    return {
        "keystones": _agg_rune_column(participants_df, "keystone_id", "keystone", base_wr, total, min_games, eb_prior),
        "secondary_trees": _agg_rune_column(participants_df, "secondary_tree_id", "tree", base_wr, total, min_games, eb_prior),
        "primary_minors": primary_minors,
        "secondary_minors": secondary_minors,
        "stat_shards": stat_shards,
    }
