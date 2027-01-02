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
import math
import zlib
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupKFold

from app.ddragon import EXCLUDED_STARTER_IDS, STAT_SHARD_GRID, ddragon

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


def _match_fold(match_ids: pd.Series, n_folds: int = 5) -> np.ndarray:
    """Deterministic hash fold per match_id for constant-RAM out-of-fold scoring."""
    return np.array([zlib.crc32(str(m).encode("utf-8")) % n_folds for m in match_ids], dtype=int)


def fit_wpa_oof_models(
    sample_df: pd.DataFrame,
    n_folds: int = 5,
) -> tuple[list[HistGradientBoostingClassifier], dict[int, float]]:
    """Fit n_folds WP models on a bounded sample and return per-slot OOF mean residuals."""
    if sample_df.empty:
        return [], {}
    df = sample_df.reset_index(drop=True)
    y = df["win"].astype(int).to_numpy()
    if len(np.unique(y)) < 2 or len(df) < 50:
        return [], {}
    folds = _match_fold(df["match_id"], n_folds)
    X_all = _build_feature_matrix(df)
    rng = np.random.default_rng(42)
    models: list[HistGradientBoostingClassifier] = []
    wp_oof = np.full(len(df), 0.5, dtype=float)
    for k in range(n_folds):
        tr_idx = np.where(folds != k)[0]
        if len(tr_idx) == 0 or len(np.unique(y[tr_idx])) < 2:
            tr_idx = np.arange(len(df))
        sampled = _sample_one_per_match_bucket(df, tr_idx, rng)
        if len(np.unique(y[sampled])) < 2:
            sampled = tr_idx
        model = HistGradientBoostingClassifier(
            max_depth=4,
            max_iter=120,
            learning_rate=0.05,
            l2_regularization=3.0,
            random_state=42 + k,
        )
        model.fit(X_all.iloc[sampled], y[sampled])
        val_mask = folds == k
        if np.any(val_mask):
            wp_oof[val_mask] = np.clip(model.predict_proba(X_all.iloc[val_mask])[:, 1], 0.02, 0.98)
        models.append(model)
    raw_oof = y.astype(float) - wp_oof
    slot_series = pd.Series(raw_oof, index=df.index).groupby(df["slot_index"].astype(int)).mean()
    slot_means = {int(slot): float(val) for slot, val in slot_series.items()}
    return models, slot_means


def score_item_wpa_oof(
    df: pd.DataFrame,
    models: list[HistGradientBoostingClassifier],
    slot_means: dict[int, float] | None = None,
) -> pd.DataFrame:
    """Score one partition strictly out-of-fold using hash(match_id) % len(models)."""
    if df.empty or not models:
        return df
    X = _build_feature_matrix(df)
    y = df["win"].astype(int).to_numpy()
    folds = _match_fold(df["match_id"], len(models))
    wp_before = np.full(len(df), 0.5, dtype=float)
    for k, model in enumerate(models):
        mask = folds == k
        if np.any(mask):
            wp_before[mask] = np.clip(model.predict_proba(X.iloc[mask])[:, 1], 0.02, 0.98)
    raw_wpa = y.astype(float) - wp_before
    if slot_means:
        offsets = df["slot_index"].astype(int).map(lambda s: slot_means.get(s, 0.0)).to_numpy(dtype=float)
        raw_wpa = raw_wpa - offsets
    df["wp_before"] = np.round(wp_before, 4)
    df["wpa"] = np.round(raw_wpa, 4)
    df["wp_after"] = np.round(np.clip(wp_before + raw_wpa, 0.01, 0.99), 4)
    return df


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


def _filter_starter_items(sdf: pd.DataFrame) -> pd.DataFrame:
    """Drop potions, biscuits, wards, and cheap consumables from starting items."""
    item_ids = sdf["item_id"].astype(int)
    mask = ~item_ids.isin(EXCLUDED_STARTER_IDS)
    keep_ids = {
        iid
        for iid in item_ids[mask].unique().tolist()
        if not (0 < int(ddragon.get_item(int(iid)).get("gold", 0)) < 300)
    }
    return sdf[item_ids.isin(keep_ids)]


@dataclass(frozen=True)
class _SlotFormatOpts:
    effective_min_games: int
    min_pick_share: float
    max_items_per_slot: int
    eb_prior: float


def _format_slot_from_grouped(
    grouped: pd.DataFrame,
    slot_idx: int,
    slot_total: int,
    slot_mean_wpa: float,
    opts: _SlotFormatOpts,
) -> dict[str, Any] | None:
    grouped = grouped.copy()
    grouped["pick_rate"] = grouped["games"] / max(1, slot_total)
    grouped["wpa_centered"] = grouped["wpa_mean"] - slot_mean_wpa
    relevant = grouped[(grouped["games"] >= opts.effective_min_games) & (grouped["pick_rate"] >= opts.min_pick_share)].copy()
    if relevant.empty:
        return None
    relevant["wpa_shrunk"] = (relevant["games"] / (relevant["games"] + opts.eb_prior)) * relevant["wpa_centered"]
    relevant["wpa_std"] = relevant["wpa_std"].fillna(0.30)
    relevant["ci95"] = 1.96 * relevant["wpa_std"] / np.sqrt(relevant["games"].clip(lower=1))
    relevant = relevant.sort_values("games", ascending=False).head(opts.max_items_per_slot)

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
            "wpa_raw": round(float(r["wpa_centered"]) * 100.0, 2),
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


def _aggregate_single_slot(
    sdf: pd.DataFrame,
    slot_idx: int,
    effective_min_games: int,
    min_pick_share: float,
    max_items_per_slot: int,
    eb_prior: float,
) -> dict[str, Any] | None:
    if slot_idx == 0 and not sdf.empty:
        sdf = _filter_starter_items(sdf)
    if sdf.empty:
        return None
    grouped = sdf.groupby("item_id", as_index=False).agg(
        games=("wpa", "count"),
        wpa_mean=("wpa", "mean"),
        wpa_std=("wpa", "std"),
        initial_wp_mean=("wp_before", "mean"),
        wins=("win", "sum"),
    )
    return _format_slot_from_grouped(
        grouped,
        slot_idx,
        len(sdf),
        float(sdf["wpa"].mean()),
        _SlotFormatOpts(effective_min_games, min_pick_share, max_items_per_slot, eb_prior),
    )


def aggregate_item_slots_from_summary(
    summary_df: pd.DataFrame,
    *,
    context: str = "all",
    min_games: int = 20,
    min_pick_share: float = 0.015,
    max_items_per_slot: int = 16,
    eb_prior: float = 120.0,
) -> list[dict[str, Any]]:
    """Aggregate SQL item slot summary rows without downloading raw item events."""
    if summary_df.empty:
        return []
    df = summary_df
    if context in ("ahead", "behind") and "game_state_context" in df.columns:
        df = df[df["game_state_context"] == context]
    if df.empty:
        return []
    rows_out: list[dict[str, Any]] = []
    for slot_idx in sorted(SLOT_LABELS):
        sdf = df[df["slot_index"] == slot_idx]
        if slot_idx == 0 and not sdf.empty:
            sdf = _filter_starter_items(sdf)
        if sdf.empty:
            continue
        games_f = sdf["games"].astype(float)
        work = sdf.assign(
            _wpa_w=sdf["wpa_mean"].astype(float) * games_f,
            _wp_w=sdf["initial_wp_mean"].astype(float) * games_f,
            _var_w=(sdf["wpa_std"].fillna(0.30).astype(float) ** 2) * games_f,
        )
        grouped = work.groupby("item_id", as_index=False).agg(
            games=("games", "sum"),
            wins=("wins", "sum"),
            _wpa_w=("_wpa_w", "sum"),
            _wp_w=("_wp_w", "sum"),
            _var_w=("_var_w", "sum"),
        )
        g_sum = grouped["games"].astype(float).clip(lower=1.0)
        grouped["wpa_mean"] = grouped["_wpa_w"] / g_sum
        grouped["initial_wp_mean"] = grouped["_wp_w"] / g_sum
        grouped["wpa_std"] = np.sqrt(np.maximum(grouped["_var_w"] / g_sum, 1e-6))
        slot_total = int(grouped["games"].sum())
        slot_mean_wpa = float(grouped["_wpa_w"].sum()) / max(1.0, float(slot_total))
        eff_min = max(1, min_games if slot_idx <= 4 else max(5, min_games // 2))
        row = _format_slot_from_grouped(
            grouped,
            slot_idx,
            slot_total,
            slot_mean_wpa,
            _SlotFormatOpts(eff_min, min_pick_share, max_items_per_slot, eb_prior),
        )
        if row:
            rows_out.append(row)
    return rows_out


def aggregate_item_slots(
    item_events_df: pd.DataFrame,
    min_games: int = 20,
    min_pick_share: float = 0.015,
    max_items_per_slot: int = 16,
    eb_prior: float = 120.0,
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
    eb_prior: float = 120.0,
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
        # Avoid Boots (slot 1) retroactively filtering Item 1 (slot 2)
        prior_sets = [
            mset
            for sel_slot, mset in slot_match_sets.items()
            if sel_slot < slot_idx and not (sel_slot == 1 and slot_idx == 2)
        ]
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


RuneStatus = Literal["strong", "weak", "neutral", "low_sample"]


def _rune_stat_entry(
    rune_meta: dict[str, Any],
    games: int,
    wins: float,
    base_wr: float,
    total: int,
    min_sig_games: int = 20,
    eb_prior: float = 100.0,
) -> dict[str, Any]:
    pick_share = games / max(1, total)
    wr = (wins / games) if games > 0 else 0.0
    wpa_val = (games / (games + eb_prior)) * (wr - base_wr) if games > 0 else 0.0
    status: RuneStatus
    if games < min_sig_games or pick_share < 0.015:
        status = "low_sample"
    else:
        se = math.sqrt(max(1e-6, base_wr * (1.0 - base_wr)) / games)
        z = (wr - base_wr) / se
        if z >= 1.96 and wpa_val >= 0.005:
            status = "strong"
        elif z <= -1.96 and wpa_val <= -0.005:
            status = "weak"
        else:
            status = "neutral"
    return {
        "id": int(rune_meta["id"]),
        "name": str(rune_meta["name"]),
        "icon_url": str(rune_meta.get("icon_url", "")),
        "games": int(games),
        "pick_rate": round(pick_share * 100.0, 1),
        "win_rate": round(wr * 100.0, 2) if games > 0 else 0.0,
        "wpa": round(wpa_val * 100.0, 2),
        "status": status,
    }


def _count_col_stats(df: pd.DataFrame, col: str) -> dict[int, tuple[int, float]]:
    if col not in df.columns or df.empty:
        return {}
    sub = df[df[col].notna() & (df[col].astype(float) > 0)]
    if sub.empty:
        return {}
    g = sub.groupby(col, as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
    return {int(r[col]): (int(r["games"]), float(r["wins"])) for _, r in g.iterrows()}


def _build_primary_trees(
    participants_df: pd.DataFrame,
    base_wr: float,
    total: int,
    min_sig_games: int,
    eb_prior: float,
) -> list[dict[str, Any]]:
    tree_counts: dict[int, tuple[int, float]] = {}
    if "keystone_id" in participants_df.columns:
        work = participants_df[["keystone_id", "win"]].copy()
        work["_tree_id"] = work["keystone_id"].apply(
            lambda kid: int(ddragon.get_keystone(int(kid)).get("tree_id", 0)) if pd.notna(kid) and int(kid) > 0 else 0
        )
        tree_counts = _count_col_stats(work, "_tree_id")
    slot_counts = [
        _count_col_stats(participants_df, col)
        for col in ("keystone_id", "primary_rune_1", "primary_rune_2", "primary_rune_3")
    ]
    out: list[dict[str, Any]] = []
    for tree in ddragon.rune_trees:
        tid = int(tree["id"])
        tg, tw = tree_counts.get(tid, (0, 0.0))
        tree_entry = _rune_stat_entry(tree, tg, tw, base_wr, total, min_sig_games, eb_prior)
        parent_wr = (tw / tg) if tg >= 20 else base_wr
        slots_out: list[list[dict[str, Any]]] = []
        for idx, slot_runes in enumerate(tree.get("slots", [])):
            counts = slot_counts[idx] if idx < len(slot_counts) else {}
            row_base = base_wr if idx == 0 else parent_wr
            slots_out.append([
                _rune_stat_entry(rm, *counts.get(int(rm["id"]), (0, 0.0)), row_base, total, min_sig_games, eb_prior)
                for rm in slot_runes
            ])
        out.append({**tree_entry, "slots": slots_out})
    return out


def _build_secondary_trees_grid(
    participants_df: pd.DataFrame,
    base_wr: float,
    total: int,
    min_sig_games: int,
    eb_prior: float,
) -> list[dict[str, Any]]:
    sec_tree_counts = _count_col_stats(participants_df, "secondary_tree_id")
    has_sec_tree = "secondary_tree_id" in participants_df.columns
    out: list[dict[str, Any]] = []
    for tree in ddragon.rune_trees:
        tid = int(tree["id"])
        tg, tw = sec_tree_counts.get(tid, (0, 0.0))
        tree_entry = _rune_stat_entry(tree, tg, tw, base_wr, total, min_sig_games, eb_prior)
        sub = participants_df[participants_df["secondary_tree_id"] == tid] if has_sec_tree else participants_df.iloc[0:0]
        c1 = _count_col_stats(sub, "secondary_rune_1")
        c2 = _count_col_stats(sub, "secondary_rune_2")
        merged: dict[int, tuple[int, float]] = dict(c1)
        for rid, (g, w) in c2.items():
            pg, pw = merged.get(rid, (0, 0.0))
            merged[rid] = (pg + g, pw + w)
        parent_wr = (tw / tg) if tg >= 20 else base_wr
        minor_slots = [
            [
                _rune_stat_entry(rm, *merged.get(int(rm["id"]), (0, 0.0)), parent_wr, total, min_sig_games, eb_prior)
                for rm in slot_runes
            ]
            for slot_runes in tree.get("slots", [])[1:]
        ]
        out.append({**tree_entry, "slots": minor_slots})
    return out


def _build_stat_shard_grid(
    participants_df: pd.DataFrame,
    base_wr: float,
    total: int,
    min_sig_games: int,
    eb_prior: float,
) -> list[dict[str, Any]]:
    col_by_label = {"Offense": "stat_offense", "Flex": "stat_flex", "Defense": "stat_defense"}
    out: list[dict[str, Any]] = []
    for row in STAT_SHARD_GRID:
        label = str(row["label"])
        counts = _count_col_stats(participants_df, col_by_label[label])
        items = [
            _rune_stat_entry(rm, *counts.get(int(rm["id"]), (0, 0.0)), base_wr, total, min_sig_games, eb_prior)
            for rm in row["items"]
        ]
        out.append({"label": label, "items": items})
    return out


def _format_top_rune_counts(
    counts: dict[int, tuple[int, float]],
    kind: str,
    base_wr: float,
    total: int,
    min_games: int,
    eb_prior: float,
) -> list[dict[str, Any]]:
    threshold = max(3, min_games)
    ranked = sorted(((rid, g, w) for rid, (g, w) in counts.items() if g >= threshold), key=lambda x: x[1], reverse=True)[:6]
    out: list[dict[str, Any]] = []
    for rid, g, w in ranked:
        if kind == "tree":
            name, icon_url = ddragon.get_tree_name(rid), ""
        else:
            meta = ddragon.get_keystone(rid) if kind == "keystone" else ddragon.get_rune(rid)
            name, icon_url = str(meta["name"]), str(meta.get("icon_url", ""))
        wpa_val = (g / (g + eb_prior)) * ((w / g) - base_wr)
        out.append({
            "id": rid,
            "name": name,
            "icon_url": icon_url,
            "games": g,
            "pick_rate": round((g / max(1, total)) * 100.0, 2),
            "wpa": round(wpa_val * 100.0, 2),
        })
    return out


def aggregate_rune_wpa_from_summary(
    summary_df: pd.DataFrame,
    total_games: int,
    base_wr: float,
    min_games: int = 15,
    eb_prior: float = 100.0,
) -> dict[str, Any]:
    """Build full rune tree & shard stats from SQL-aggregated (slot_kind, parent_id, rune_id, games, wins)."""
    if summary_df.empty or total_games <= 0:
        return {"keystones": [], "secondary_trees": [], "primary_trees": [], "secondary_trees_grid": [], "stat_shard_grid": []}

    by_kind: dict[str, dict[int, tuple[int, float]]] = {}
    sec_by_tree: dict[int, dict[int, tuple[int, float]]] = {}
    for _, r in summary_df.iterrows():
        kind, pid, rid = str(r["slot_kind"]), int(r["parent_id"]), int(r["rune_id"])
        g, w = int(r["games"]), float(r["wins"])
        if kind == "secondary_rune":
            bucket = sec_by_tree.setdefault(pid, {})
            pg, pw = bucket.get(rid, (0, 0.0))
            bucket[rid] = (pg + g, pw + w)
        else:
            bucket = by_kind.setdefault(kind, {})
            pg, pw = bucket.get(rid, (0, 0.0))
            bucket[rid] = (pg + g, pw + w)

    min_sig_games = max(20, min_games)
    ks_counts = by_kind.get("keystone_id", {})
    prim_tree_counts: dict[int, tuple[int, float]] = {}
    for kid, (g, w) in ks_counts.items():
        tid = int(ddragon.get_keystone(kid).get("tree_id", 0))
        if tid > 0:
            pg, pw = prim_tree_counts.get(tid, (0, 0.0))
            prim_tree_counts[tid] = (pg + g, pw + w)

    slot_counts = [
        ks_counts,
        by_kind.get("primary_rune_1", {}),
        by_kind.get("primary_rune_2", {}),
        by_kind.get("primary_rune_3", {}),
    ]
    primary_trees: list[dict[str, Any]] = []
    for tree in ddragon.rune_trees:
        tid = int(tree["id"])
        tg, tw = prim_tree_counts.get(tid, (0, 0.0))
        tree_entry = _rune_stat_entry(tree, tg, tw, base_wr, total_games, min_sig_games, eb_prior)
        parent_wr = (tw / tg) if tg >= 20 else base_wr
        slots_out = [
            [
                _rune_stat_entry(rm, *slot_counts[idx].get(int(rm["id"]), (0, 0.0)), base_wr if idx == 0 else parent_wr, total_games, min_sig_games, eb_prior)
                for rm in slot_runes
            ]
            for idx, slot_runes in enumerate(tree.get("slots", []))
            if idx < len(slot_counts)
        ]
        primary_trees.append({**tree_entry, "slots": slots_out})

    sec_tree_counts = by_kind.get("secondary_tree_id", {})
    secondary_trees_grid: list[dict[str, Any]] = []
    for tree in ddragon.rune_trees:
        tid = int(tree["id"])
        tg, tw = sec_tree_counts.get(tid, (0, 0.0))
        tree_entry = _rune_stat_entry(tree, tg, tw, base_wr, total_games, min_sig_games, eb_prior)
        parent_wr = (tw / tg) if tg >= 20 else base_wr
        merged = sec_by_tree.get(tid, {})
        minor_slots = [
            [
                _rune_stat_entry(rm, *merged.get(int(rm["id"]), (0, 0.0)), parent_wr, total_games, min_sig_games, eb_prior)
                for rm in slot_runes
            ]
            for slot_runes in tree.get("slots", [])[1:]
        ]
        secondary_trees_grid.append({**tree_entry, "slots": minor_slots})

    col_by_label = {"Offense": "stat_offense", "Flex": "stat_flex", "Defense": "stat_defense"}
    stat_shard_grid = [
        {
            "label": str(row["label"]),
            "items": [
                _rune_stat_entry(rm, *by_kind.get(col_by_label[str(row["label"])], {}).get(int(rm["id"]), (0, 0.0)), base_wr, total_games, min_sig_games, eb_prior)
                for rm in row["items"]
            ],
        }
        for row in STAT_SHARD_GRID
    ]
    return {
        "keystones": _format_top_rune_counts(ks_counts, "keystone", base_wr, total_games, min_games, eb_prior),
        "secondary_trees": _format_top_rune_counts(sec_tree_counts, "tree", base_wr, total_games, min_games, eb_prior),
        "primary_trees": primary_trees,
        "secondary_trees_grid": secondary_trees_grid,
        "stat_shard_grid": stat_shard_grid,
    }


def aggregate_rune_wpa(
    participants_df: pd.DataFrame,
    min_games: int = 15,
    eb_prior: float = 100.0,
) -> dict[str, Any]:
    """Compute baseline-adjusted delta for keystones, secondary trees, rune trees, and stat shards."""
    if participants_df.empty:
        return {
            "keystones": [],
            "secondary_trees": [],
            "primary_trees": [],
            "secondary_trees_grid": [],
            "stat_shard_grid": [],
        }

    base_wr = float(participants_df["win"].astype(float).mean())
    total = len(participants_df)
    min_sig_games = max(20, min_games)

    return {
        "keystones": _agg_rune_column(participants_df, "keystone_id", "keystone", base_wr, total, min_games, eb_prior),
        "secondary_trees": _agg_rune_column(participants_df, "secondary_tree_id", "tree", base_wr, total, min_games, eb_prior),
        "primary_trees": _build_primary_trees(participants_df, base_wr, total, min_sig_games, eb_prior),
        "secondary_trees_grid": _build_secondary_trees_grid(participants_df, base_wr, total, min_sig_games, eb_prior),
        "stat_shard_grid": _build_stat_shard_grid(participants_df, base_wr, total, min_sig_games, eb_prior),
    }
