"""Skill-Curve / Mastery Gain engine.

Uses live Riot champion mastery points when available (<5k, 5k-25k, 25k-100k, 100k+),
falling back to champ_games_played only for synthetic demo data.
Shares one bucket definition and EB shrinkage across overview and detail pages.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

POINTS_BUCKETS: list[tuple[str, int, int]] = [
    ("<5k", 0, 4999),
    ("5k–25k", 5000, 24999),
    ("25k–100k", 25000, 99999),
    ("100k+", 100000, 10**9),
]

GAMES_BUCKETS: list[tuple[str, int, int]] = [
    ("1–5", 0, 5),
    ("6–20", 6, 20),
    ("21–50", 21, 50),
    ("51–150", 51, 150),
    ("150+", 151, 10**9),
]

EB_PRIOR = 50.0
MIN_BUCKET_GAMES = 15


def _select_source(df: pd.DataFrame) -> tuple[str, list[tuple[str, int, int]]]:
    if "mastery_points" in df.columns and (df["mastery_points"].fillna(0) > 0).any():
        return "mastery_points", POINTS_BUCKETS
    return "champ_games_played", GAMES_BUCKETS


def _label_for(val: int, buckets: list[tuple[str, int, int]]) -> str:
    for label, lo, hi in buckets:
        if lo <= val <= hi:
            return label
    return buckets[-1][0]


def compute_mastery_curve(participants_df: pd.DataFrame) -> dict[str, Any]:
    if participants_df.empty:
        return {"floor_wr": None, "ceiling_wr": None, "mastery_delta": None, "buckets": []}

    col, spec = _select_source(participants_df)
    src = (
        participants_df[participants_df["mastery_points"].fillna(0) > 0]
        if col == "mastery_points"
        else participants_df
    )
    if src.empty:
        return {"floor_wr": None, "ceiling_wr": None, "mastery_delta": None, "buckets": []}
    base_wr = float(src["win"].astype(float).mean())
    df = src[[col, "win"]].copy()
    df["bucket"] = df[col].fillna(0).astype(int).map(lambda v: _label_for(v, spec))
    g = df.groupby("bucket", as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
    by_label = {str(r["bucket"]): r for _, r in g.iterrows()}

    buckets: list[dict[str, Any]] = []
    for label, _, _ in spec:
        r = by_label.get(label)
        if r is None:
            continue
        n = int(r["games"])
        shrunk_wr = (float(r["wins"]) + EB_PRIOR * base_wr) / (n + EB_PRIOR) * 100.0
        buckets.append({"bucket": label, "games": n, "win_rate": round(shrunk_wr, 2)})

    low_b = next((b for b in buckets if b["games"] >= MIN_BUCKET_GAMES), None)
    high_b = next((b for b in reversed(buckets) if b["games"] >= MIN_BUCKET_GAMES), None)
    if low_b and high_b and low_b["bucket"] != high_b["bucket"]:
        return {
            "floor_wr": round(float(low_b["win_rate"]), 2),
            "ceiling_wr": round(float(high_b["win_rate"]), 2),
            "mastery_delta": round(float(high_b["win_rate"] - low_b["win_rate"]), 2),
            "buckets": buckets,
        }
    return {
        "floor_wr": round(float(low_b["win_rate"]), 2) if low_b else None,
        "ceiling_wr": round(float(high_b["win_rate"]), 2) if high_b else None,
        "mastery_delta": None,
        "buckets": buckets,
    }


def compute_all_mastery_deltas(participants_df: pd.DataFrame) -> dict[int, float | None]:
    if participants_df.empty:
        return {}
    out: dict[int, float | None] = {}
    for cid, grp in participants_df.groupby("champion_id"):
        curve = compute_mastery_curve(grp)
        out[int(cid)] = curve["mastery_delta"]
    return out


def compute_mastery_curve_from_summary(summary_df: pd.DataFrame, champion_id: int) -> dict[str, Any]:
    """Compute mastery curve for one champion from SQL-aggregated (champion_id, [role,] bucket, games, wins)."""
    empty: dict[str, Any] = {"floor_wr": None, "ceiling_wr": None, "mastery_delta": None, "buckets": []}
    if summary_df.empty:
        return empty
    sub = summary_df[summary_df["champion_id"] == champion_id]
    if sub.empty:
        return empty
    g = sub.groupby("bucket", as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
    points_labels = {lbl for lbl, _, _ in POINTS_BUCKETS}
    spec = POINTS_BUCKETS if g["bucket"].isin(points_labels).any() else GAMES_BUCKETS
    if spec is POINTS_BUCKETS:
        g = g[g["bucket"].isin(points_labels)]
    if g.empty:
        return empty
    base_wr = float(g["wins"].sum()) / max(1.0, float(g["games"].sum()))
    by_label = {str(r["bucket"]): r for _, r in g.iterrows()}
    buckets: list[dict[str, Any]] = []
    for label, _, _ in spec:
        r = by_label.get(label)
        if r is None:
            continue
        n = int(r["games"])
        shrunk_wr = (float(r["wins"]) + EB_PRIOR * base_wr) / (n + EB_PRIOR) * 100.0
        buckets.append({"bucket": label, "games": n, "win_rate": round(shrunk_wr, 2)})

    low_b = next((b for b in buckets if b["games"] >= MIN_BUCKET_GAMES), None)
    high_b = next((b for b in reversed(buckets) if b["games"] >= MIN_BUCKET_GAMES), None)
    if low_b and high_b and low_b["bucket"] != high_b["bucket"]:
        return {
            "floor_wr": round(float(low_b["win_rate"]), 2),
            "ceiling_wr": round(float(high_b["win_rate"]), 2),
            "mastery_delta": round(float(high_b["win_rate"] - low_b["win_rate"]), 2),
            "buckets": buckets,
        }
    return {
        "floor_wr": round(float(low_b["win_rate"]), 2) if low_b else None,
        "ceiling_wr": round(float(high_b["win_rate"]), 2) if high_b else None,
        "mastery_delta": None,
        "buckets": buckets,
    }


def compute_all_mastery_deltas_from_summary(summary_df: pd.DataFrame) -> dict[int, float | None]:
    """Compute mastery_delta per champion from SQL-aggregated (champion_id, [role,] bucket, games, wins)."""
    if summary_df.empty:
        return {}
    df = (
        summary_df.groupby(["champion_id", "bucket"], as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
        if "role" in summary_df.columns
        else summary_df
    )
    order = {lbl: idx for idx, (lbl, _, _) in enumerate([*POINTS_BUCKETS, *GAMES_BUCKETS])}
    points_labels = {lbl for lbl, _, _ in POINTS_BUCKETS}
    out: dict[int, float | None] = {}
    for cid, grp in df.groupby("champion_id"):
        if grp["bucket"].isin(points_labels).any():
            grp = grp[grp["bucket"].isin(points_labels)]
        total = float(grp["games"].sum())
        base_wr = float(grp["wins"].sum()) / max(1.0, total)
        valid = []
        for _, r in grp.iterrows():
            n = int(r["games"])
            if n >= MIN_BUCKET_GAMES:
                lbl = str(r["bucket"])
                wr = (float(r["wins"]) + EB_PRIOR * base_wr) / (n + EB_PRIOR) * 100.0
                valid.append((order.get(lbl, 99), lbl, wr))
        valid.sort(key=lambda x: x[0])
        if len(valid) >= 2 and valid[0][1] != valid[-1][1]:
            out[int(cid)] = round(float(valid[-1][2] - valid[0][2]), 2)
        else:
            out[int(cid)] = None
    return out
