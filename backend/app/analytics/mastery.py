"""Skill-Curve / Mastery Delta engine.

Measures how a champion's win rate improves with player experience (games played / mastery),
reporting floor (1-5 games), ceiling (150+ games), and Mastery Delta.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

MASTERY_BUCKETS = [
    ("1-5", 0, 5),
    ("6-20", 6, 20),
    ("21-50", 21, 50),
    ("51-150", 51, 150),
    ("150+", 151, 10**9),
]


def _bucket_label(games_played: int) -> str:
    for label, lo, hi in MASTERY_BUCKETS:
        if lo <= games_played <= hi:
            return label
    return "150+"


def compute_mastery_curve(participants_df: pd.DataFrame) -> dict[str, Any]:
    if participants_df.empty:
        return {"floor_wr": 50.0, "ceiling_wr": 50.0, "mastery_delta": 0.0, "buckets": []}

    df = participants_df[["champ_games_played", "win"]].copy()
    df["bucket"] = df["champ_games_played"].astype(int).map(_bucket_label)
    g = df.groupby("bucket", as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
    by_label = {r["bucket"]: r for _, r in g.iterrows()}

    buckets: list[dict[str, Any]] = []
    for label, _, _ in MASTERY_BUCKETS:
        if label not in by_label:
            continue
        r = by_label[label]
        n = int(r["games"])
        wr = float(r["wins"]) / max(1, n) * 100.0
        buckets.append({
            "bucket": label,
            "games": n,
            "win_rate": round(wr, 2),
        })

    if len(buckets) >= 2:
        floor_wr = buckets[0]["win_rate"]
        ceiling_wr = buckets[-1]["win_rate"]
    elif len(buckets) == 1:
        floor_wr = ceiling_wr = buckets[0]["win_rate"]
    else:
        floor_wr = ceiling_wr = 50.0

    return {
        "floor_wr": round(floor_wr, 2),
        "ceiling_wr": round(ceiling_wr, 2),
        "mastery_delta": round(ceiling_wr - floor_wr, 2),
        "buckets": buckets,
    }


def compute_all_mastery_deltas(participants_df: pd.DataFrame) -> dict[int, float]:
    if participants_df.empty:
        return {}
    df = participants_df[["champion_id", "champ_games_played", "win"]].copy()
    df["bucket"] = np.where(
        df["champ_games_played"] <= 10,
        "low",
        np.where(df["champ_games_played"] >= 60, "high", "mid"),
    )
    g = df.groupby(["champion_id", "bucket"], as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
    piv_w = g.pivot(index="champion_id", columns="bucket", values="wins").fillna(0)
    piv_n = g.pivot(index="champion_id", columns="bucket", values="games").fillna(0)
    out: dict[int, float] = {}
    for cid in piv_n.index:
        lo_n = float(piv_n.loc[cid].get("low", 0))
        hi_n = float(piv_n.loc[cid].get("high", 0))
        if lo_n >= 5 and hi_n >= 5:
            lo_wr = float(piv_w.loc[cid].get("low", 0)) / lo_n
            hi_wr = float(piv_w.loc[cid].get("high", 0)) / hi_n
            out[int(cid)] = round((hi_wr - lo_wr) * 100.0, 2)
        else:
            out[int(cid)] = 0.0
    return out
