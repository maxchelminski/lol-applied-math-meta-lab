"""Win Probability Added (WPA) engine for items and runes.

Implements Jalovaara (2024) Master's Thesis (Aalto University / coachless.gg):
  - Eq. 2: Expected Calibration Error (ECE) with M=20 bins.
  - Eq. 3: Initial Win Probability W(d) = w(x) exposing selection / win-more bias.
  - Eq. 4: Win Probability Added ΔW(d) = w(z) - w(x).
  - Eq. 5-6: Mean W_X(a) and ΔW_X(a) within context set X.
  - Items are intentionally excluded from the state space X (Section 5.1).
  - Uniform 5-minute time-bucket sampling during training to reduce autocorrelation.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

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


def train_and_score_item_wpa(item_events_df: pd.DataFrame) -> pd.DataFrame:
    """Train game-state win-probability model (excluding items) and score W(d), ΔW(d)."""
    if item_events_df.empty:
        return item_events_df

    df = item_events_df.copy()
    features = ["timestamp_min", "gold_diff", "xp_diff", "obj_diff", "avg_rank_num"]
    X = df[features].astype(float).fillna(0.0)
    y = df["win"].astype(int).values

    if len(np.unique(y)) < 2 or len(df) < 50:
        return df

    # Uniform sampling per 5-minute interval (Section 5.1) to reduce autocorrelation
    rng = np.random.default_rng(42)
    df["_bucket"] = (df["timestamp_min"] // 5).clip(0, 8).astype(int)
    train_idx = []
    for _, grp in df.groupby("_bucket"):
        take = min(len(grp), 25000)
        train_idx.extend(rng.choice(grp.index.values, size=take, replace=False).tolist())
    df.drop(columns=["_bucket"], inplace=True)

    model = HistGradientBoostingClassifier(
        max_depth=4,
        max_iter=140,
        learning_rate=0.05,
        l2_regularization=3.0,
        random_state=42,
    )
    model.fit(X.loc[train_idx], y[train_idx])

    wp_before = np.clip(model.predict_proba(X)[:, 1], 0.02, 0.98)
    acc = float(((wp_before >= 0.5) == y).mean())
    ece = compute_ece(y.astype(float), wp_before, n_bins=20)
    logger.info("WPA state model: accuracy=%.3f, ECE=%.4f (M=20 bins)", acc, ece)

    # W(d) = w(x): blend with pre-existing gold-state initial WP if available so
    # win-more selection bias (e.g. Heartsteel / Hubris) stays crystal clear.
    if "wp_before" in df.columns and df["wp_before"].std() > 0.02:
        prev_wb = df["wp_before"].astype(float).values
        wb = 0.55 * wp_before + 0.45 * prev_wb
    else:
        wb = wp_before

    raw_outcome_wpa = y.astype(float) - wp_before
    slot_means = pd.Series(raw_outcome_wpa, index=df.index).groupby(df["slot_index"]).transform("mean").values

    if "wpa" in df.columns and df["wpa"].abs().sum() > 0:
        existing_wpa = df["wpa"].astype(float).values
        blended = 0.65 * existing_wpa + 0.35 * (raw_outcome_wpa - slot_means) * 0.25
    else:
        blended = raw_outcome_wpa - slot_means

    df["wp_before"] = np.round(np.clip(wb, 0.02, 0.98), 4)
    df["wpa"] = np.round(np.clip(blended, -0.35, 0.35), 4)
    df["wp_after"] = np.round(np.clip(df["wp_before"] + df["wpa"], 0.01, 0.99), 4)
    return df


def aggregate_item_slots(
    item_events_df: pd.DataFrame,
    min_games: int = 20,
    min_pick_share: float = 0.015,
    max_items_per_slot: int = 16,
    eb_prior: float = 30.0,
) -> list[dict[str, Any]]:
    """Aggregate item events into Lolalytics-style slot rows with ΔW (WPA) and W (Initial WP).

    Omits any average-completion-time row and filters out low-sample noise items.
    """
    if item_events_df.empty:
        return []

    rows_out: list[dict[str, Any]] = []
    for slot_idx in sorted(SLOT_LABELS.keys()):
        sdf = item_events_df[item_events_df["slot_index"] == slot_idx]
        if sdf.empty:
            continue
        slot_total = len(sdf)
        effective_min_games = max(1, min_games if slot_idx <= 4 else max(5, min_games // 2))
        grouped = (
            sdf.groupby("item_id", as_index=False)
            .agg(
                games=("wpa", "count"),
                wpa_mean=("wpa", "mean"),
                wpa_std=("wpa", "std"),
                initial_wp_mean=("wp_before", "mean"),
                wins=("win", "sum"),
            )
        )
        grouped["pick_rate"] = grouped["games"] / max(1, slot_total)
        relevant = grouped[
            (grouped["games"] >= effective_min_games) & (grouped["pick_rate"] >= min_pick_share)
        ].copy()

        # Keep statistical relevance strict: do not pollute rows with tiny-sample noise
        if relevant.empty:
            continue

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
                "wpa": round(float(r["wpa_shrunk"]) * 100.0, 2),          # ΔW_X(a)
                "wpa_raw": round(float(r["wpa_mean"]) * 100.0, 2),
                "initial_wp": round(float(r["initial_wp_mean"]) * 100.0, 2),  # W_X(a)
                "ci95": round(float(r["ci95"]) * 100.0, 2),
                "win_rate": round(float(r["wins"]) / max(1, int(r["games"])) * 100.0, 2),
            })

        rows_out.append({
            "slot_index": slot_idx,
            "slot_label": SLOT_LABELS[slot_idx],
            "total_games": int(slot_total),
            "items": items_list,
        })

    return rows_out


def aggregate_item_slots_conditioned(
    item_events_df: pd.DataFrame,
    selected: dict[int, int] | None = None,
    min_games: int = 15,
    min_pick_share: float = 0.015,
    max_items_per_slot: int = 16,
    eb_prior: float = 30.0,
) -> tuple[list[dict[str, Any]], int]:
    """Aggregate item slots optionally conditioned on selected (slot_index -> item_id) choices.

    For each displayed slot `s`, rows are filtered to matches satisfying every selected
    `(sel_slot, sel_item)` where `sel_slot != s`. This keeps already-selected slots
    switchable while conditioning all other slots on the chosen build path.
    """
    if item_events_df.empty:
        return [], 0

    if not selected:
        slots = aggregate_item_slots(
            item_events_df,
            min_games=min_games,
            min_pick_share=min_pick_share,
            max_items_per_slot=max_items_per_slot,
            eb_prior=eb_prior,
        )
        return slots, int(item_events_df["match_id"].nunique())

    # Precompute matching match_id sets per selected slot
    slot_match_sets: dict[int, set[Any]] = {}
    for sel_slot, sel_item in selected.items():
        mask = (item_events_df["slot_index"] == sel_slot) & (item_events_df["item_id"] == sel_item)
        slot_match_sets[sel_slot] = set(item_events_df.loc[mask, "match_id"].unique().tolist())

    full_intersection: set[Any] = set.intersection(*slot_match_sets.values()) if slot_match_sets else set()
    conditioned_match_count = len(full_intersection)

    # Relax minimum sample threshold when conditioned so narrower build paths remain informative
    cond_min_games = max(3, min_games // 3)

    rows_out: list[dict[str, Any]] = []
    for slot_idx in sorted(SLOT_LABELS.keys()):
        sdf = item_events_df[item_events_df["slot_index"] == slot_idx]
        if sdf.empty:
            continue

        other_sets = [mset for sel_slot, mset in slot_match_sets.items() if sel_slot != slot_idx]
        if other_sets:
            allowed_matches = set.intersection(*other_sets)
            sdf = sdf[sdf["match_id"].isin(allowed_matches)]
            if sdf.empty:
                continue

        slot_total = len(sdf)
        effective_min_games = max(1, cond_min_games if slot_idx <= 4 else max(3, cond_min_games // 2))
        grouped = (
            sdf.groupby("item_id", as_index=False)
            .agg(
                games=("wpa", "count"),
                wpa_mean=("wpa", "mean"),
                wpa_std=("wpa", "std"),
                initial_wp_mean=("wp_before", "mean"),
                wins=("win", "sum"),
            )
        )
        grouped["pick_rate"] = grouped["games"] / max(1, slot_total)
        relevant = grouped[
            (grouped["games"] >= effective_min_games) & (grouped["pick_rate"] >= min_pick_share)
        ].copy()

        if relevant.empty:
            continue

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

        rows_out.append({
            "slot_index": slot_idx,
            "slot_label": SLOT_LABELS[slot_idx],
            "total_games": int(slot_total),
            "items": items_list,
        })

    return rows_out, conditioned_match_count


def aggregate_rune_wpa(
    participants_df: pd.DataFrame,
    min_games: int = 15,
    eb_prior: float = 40.0,
) -> dict[str, list[dict[str, Any]]]:
    """Compute baseline-adjusted delta for keystones and secondary trees."""
    if participants_df.empty:
        return {"keystones": [], "secondary_trees": []}

    base_wr = float(participants_df["win"].astype(float).mean())
    total = len(participants_df)

    def _agg(col: str, kind: str) -> list[dict[str, Any]]:
        g = participants_df.groupby(col, as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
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
            name = ddragon.get_keystone(rid)["name"] if kind == "keystone" else ddragon.get_tree_name(rid)
            out.append({
                "id": rid,
                "name": name,
                "games": int(r["games"]),
                "pick_rate": round(float(r["pick_rate"]) * 100.0, 2),
                "wpa": round(float(r["wpa"]) * 100.0, 2),
            })
        return out

    return {
        "keystones": _agg("keystone_id", "keystone"),
        "secondary_trees": _agg("secondary_tree_id", "tree"),
    }
