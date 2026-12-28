"""Generate a realistic 90-day multi-region all-ranks demo dataset in DuckDB + Parquet.

Populates:
  - Jalovaara (2024) style Initial Win Probability W(d) and Win Probability Added ΔW(d)
    (e.g., Heartsteel/Hubris/Rabadon's have high Initial WP W = win-more bias)
  - MachineLoLing (2026) style minute-by-minute ΔWP/min with all 5 curve shapes:
    Rising, Falling, U-Shaped, Inverted-U, and Flat
  - Full 5x5 opposing-role pair statistics for MachineLoLing 5-role cross-lane blindability

Usage:
    python -m app.ingestion.seed_demo
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

import numpy as np
import pandas as pd

from app.config import get_settings
from app.storage.repository import DuckDBRepository

logger = logging.getLogger(__name__)

ROLES = ["TOP", "JUNGLE", "MID", "BOT", "SUPPORT"]
REGIONS = ["na1", "euw1", "kr"]
REGION_WEIGHTS = [0.34, 0.36, 0.30]

TIERS = ["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER"]
TIER_WEIGHTS = [0.09, 0.14, 0.21, 0.20, 0.15, 0.11, 0.06, 0.025, 0.01, 0.005]
TIER_TO_NUM = {t: float(i + 1) for i, t in enumerate(TIERS)}

# (champ_id, name, primary_role, archetype_cluster, base_wr_logit, curve_shape, blind_risk, mastery_gain, item_pool_type)
CHAMP_ROSTER: list[tuple[Any, ...]] = [
    # TOP (11)
    (266, "Aatrox", "TOP", 0, 0.03, "Inverted-U", 0.32, 0.045, "bruiser"),
    (122, "Darius", "TOP", 1, 0.04, "Falling", 0.56, 0.032, "bruiser"),
    (164, "Camille", "TOP", 2, 0.01, "U-Shaped", 0.44, 0.062, "bruiser"),
    (114, "Fiora", "TOP", 2, 0.02, "U-Shaped", 0.58, 0.072, "bruiser"),
    (24, "Jax", "TOP", 2, 0.04, "Flat", 0.42, 0.048, "bruiser"),
    (54, "Malphite", "TOP", 3, 0.06, "Inverted-U", 0.68, 0.018, "tank"),
    (516, "Ornn", "TOP", 3, 0.05, "Rising", 0.22, 0.025, "tank"),
    (10, "Kayle", "TOP", 4, 0.02, "Rising", 0.72, 0.052, "ap_carry"),
    (58, "Renekton", "TOP", 0, -0.02, "Falling", 0.30, 0.035, "bruiser"),
    (36, "Dr. Mundo", "TOP", 4, 0.05, "Rising", 0.50, 0.022, "tank"),
    (2, "Olaf", "TOP", 0, 0.03, "Falling", 0.32, 0.036, "bruiser"),
    # JUNGLE (9)
    (64, "Lee Sin", "JUNGLE", 0, -0.03, "Falling", 0.34, 0.078, "bruiser"),
    (254, "Vi", "JUNGLE", 3, 0.04, "Inverted-U", 0.24, 0.028, "bruiser"),
    (59, "Jarvan IV", "JUNGLE", 3, 0.05, "Falling", 0.22, 0.026, "bruiser"),
    (120, "Hecarim", "JUNGLE", 0, 0.02, "Inverted-U", 0.38, 0.044, "bruiser"),
    (121, "Kha'Zix", "JUNGLE", 2, 0.04, "U-Shaped", 0.46, 0.055, "assassin"),
    (104, "Graves", "JUNGLE", 1, -0.01, "Flat", 0.34, 0.058, "assassin"),
    (32, "Amumu", "JUNGLE", 3, 0.08, "Inverted-U", 0.28, 0.014, "tank"),
    (56, "Nocturne", "JUNGLE", 3, 0.05, "Inverted-U", 0.32, 0.024, "bruiser"),
    (131, "Diana", "JUNGLE", 3, 0.02, "Inverted-U", 0.36, 0.038, "ap_carry"),
    # MID (8)
    (103, "Ahri", "MID", 3, 0.04, "Flat", 0.16, 0.034, "mage"),
    (61, "Orianna", "MID", 4, 0.01, "Rising", 0.20, 0.056, "mage"),
    (134, "Syndra", "MID", 1, 0.03, "Rising", 0.36, 0.052, "mage"),
    (112, "Viktor", "MID", 4, 0.02, "Rising", 0.28, 0.048, "mage"),
    (157, "Yasuo", "MID", 3, -0.02, "U-Shaped", 0.66, 0.074, "adc"),
    (238, "Zed", "MID", 2, -0.01, "Inverted-U", 0.52, 0.068, "assassin"),
    (3, "Galio", "MID", 3, 0.06, "Inverted-U", 0.30, 0.028, "mage"),
    (79, "Gragas", "MID", 0, 0.01, "Inverted-U", 0.22, 0.046, "mage"),
    # BOT (6)
    (222, "Jinx", "BOT", 4, 0.06, "Rising", 0.28, 0.032, "adc"),
    (145, "Kai'Sa", "BOT", 3, 0.02, "Inverted-U", 0.26, 0.048, "adc"),
    (81, "Ezreal", "BOT", 1, -0.03, "Inverted-U", 0.22, 0.060, "adc"),
    (202, "Jhin", "BOT", 1, 0.04, "Flat", 0.20, 0.030, "adc"),
    (51, "Caitlyn", "BOT", 1, 0.02, "U-Shaped", 0.30, 0.042, "adc"),
    (22, "Ashe", "BOT", 4, 0.05, "Flat", 0.22, 0.022, "adc"),
    # SUPPORT (8)
    (412, "Thresh", "SUPPORT", 0, 0.01, "Flat", 0.24, 0.064, "tank_sup"),
    (89, "Leona", "SUPPORT", 3, 0.05, "Inverted-U", 0.32, 0.020, "tank_sup"),
    (111, "Nautilus", "SUPPORT", 3, 0.04, "U-Shaped", 0.30, 0.022, "tank_sup"),
    (12, "Alistar", "SUPPORT", 3, 0.03, "Rising", 0.34, 0.026, "tank_sup"),
    (526, "Rell", "SUPPORT", 3, 0.06, "Rising", 0.36, 0.030, "tank_sup"),
    (117, "Lulu", "SUPPORT", 4, 0.04, "Rising", 0.26, 0.024, "enchanter"),
    (16, "Soraka", "SUPPORT", 4, 0.05, "Rising", 0.42, 0.026, "enchanter"),
    (99, "Lux", "SUPPORT", 1, 0.02, "Falling", 0.40, 0.024, "mage"),
]

ITEM_POOLS: dict[str, dict[str, list[int]]] = {
    "bruiser": {"starting": [1055, 1054], "boots": [3047, 3111, 3158], "items": [6692, 6610, 3078, 3071, 3053, 6333, 3161, 3748, 3074]},
    "tank": {"starting": [1054, 1103], "boots": [3047, 3111, 3009], "items": [3068, 3084, 3075, 3143, 3065, 2504, 3110]},
    "assassin": {"starting": [1055, 1101], "boots": [3158, 3111, 3047], "items": [6697, 6692, 6696, 3814, 6676, 3036, 3071]},
    "mage": {"starting": [1056, 3865], "boots": [3020, 3158, 3111], "items": [6655, 6653, 3118, 4645, 3089, 3157, 3135, 3165, 3102]},
    "ap_carry": {"starting": [1056, 1102], "boots": [3006, 3020, 3111], "items": [3115, 6653, 4645, 3089, 3157, 3135, 3102]},
    "adc": {"starting": [1055], "boots": [3006, 3009, 3047], "items": [6672, 6676, 3031, 3036, 3033, 3046, 3094, 3072, 3153, 3004]},
    "tank_sup": {"starting": [3865], "boots": [3009, 3158, 3047, 3111], "items": [3190, 3050, 3107, 3075, 3110, 2504]},
    "enchanter": {"starting": [3865], "boots": [3158, 3009, 3020], "items": [6617, 6620, 3107, 3504, 2065, 3165]},
}

KEYSTONE_POOLS: dict[str, list[int]] = {
    "bruiser": [8010, 8005, 8437],
    "tank": [8437, 8439, 8230],
    "assassin": [8112, 8128, 8369],
    "mage": [8229, 8214, 8112, 8369],
    "ap_carry": [8005, 8008, 8021],
    "adc": [8008, 8021, 8005, 9923],
    "tank_sup": [8439, 8465, 8230],
    "enchanter": [8214, 8465, 8229],
}

SECONDARY_TREES = [8000, 8100, 8200, 8300, 8400]

ANTI_TANK_ITEMS = {3071, 3036, 3135, 3153, 6653}
ANTI_AP_ITEMS = {2504, 3065, 3102, 3111, 3814}
ANTI_HEAL_ITEMS = {3033, 3075, 3165}
WIN_MORE_ITEMS = {3084, 6697, 3089, 3031, 6676, 4645}  # High Initial WP W (Jalovaara selection bias!)
DEFENSIVE_ITEMS = {3157, 3053, 3190, 3107, 3110, 3068}

ICONIC_SYNERGIES = [
    (157, 54, 0.28), (157, 3, 0.20), (157, 12, 0.16), (157, 111, 0.15),
    (222, 117, 0.24), (222, 412, 0.15), (145, 111, 0.20), (145, 89, 0.17),
    (145, 526, 0.16), (51, 99, 0.20), (202, 89, 0.14), (61, 59, 0.22),
    (61, 54, 0.19), (131, 157, 0.17), (131, 32, 0.16), (516, 222, 0.15),
    (516, 112, 0.13), (16, 36, 0.13), (2, 117, 0.17), (2, 16, 0.14),
]

ICONIC_COUNTERS = [
    (54, 24, 0.26), (54, 157, 0.22), (114, 516, 0.18), (114, 36, 0.24),
    (122, 516, 0.15), (122, 10, 0.28), (24, 164, 0.18), (3, 134, 0.18),
    (3, 103, 0.13), (157, 61, 0.14), (58, 10, 0.24), (89, 16, 0.18),
    (111, 117, 0.14), (526, 89, 0.14),
]


def _sigmoid(x: np.ndarray | float) -> np.ndarray | float:
    return 1.0 / (1.0 + np.exp(-x))


def _curve_velocity(shape: str, minute: int) -> float:
    """Target instantaneous ΔWP/min (in fraction, e.g., 0.008 = +0.8% WR/min)."""
    t = (minute - 22.0) / 12.0  # roughly -1.0 at 10m, 0 at 22m, +1.5 at 40m
    if shape == "Rising":
        return 0.0085 * t + 0.001
    if shape == "Falling":
        return -0.0085 * t - 0.001
    if shape == "U-Shaped":
        return 0.009 * (t ** 2 - 0.45)
    if shape == "Inverted-U":
        return -0.009 * (t ** 2 - 0.45)
    return 0.0005 * np.sin(t)


def generate_demo_data(n_matches: int = 8000, days: int = 90, seed: int = 42) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    champ_by_role: dict[str, list[tuple[Any, ...]]] = {r: [] for r in ROLES}
    for c in CHAMP_ROSTER:
        champ_by_role[c[2]].append(c)

    syn_bonus: dict[tuple[int, int], float] = {}
    for a, b, v in ICONIC_SYNERGIES:
        syn_bonus[(a, b)] = v
        syn_bonus[(b, a)] = v

    ctr_bonus: dict[tuple[int, int], float] = {}
    for a, b, v in ICONIC_COUNTERS:
        ctr_bonus[(a, b)] = v
        ctr_bonus[(b, a)] = -v

    end_date = dt.date.today()
    dates = [end_date - dt.timedelta(days=int(d)) for d in rng.integers(0, days, size=n_matches)]
    regions = rng.choice(REGIONS, size=n_matches, p=REGION_WEIGHTS)
    tiers = rng.choice(TIERS, size=n_matches, p=TIER_WEIGHTS)
    durations = np.clip(rng.normal(1740, 310, size=n_matches), 960, 2700).astype(int)

    matches_rows, part_rows, item_rows, scaling_rows = [], [], [], []
    pair_accum: dict[tuple[Any, ...], list[float]] = {}

    for m_idx in range(n_matches):
        match_id = f"{str(regions[m_idx]).upper()}_{100000 + m_idx}"
        match_date = dates[m_idx]
        region = str(regions[m_idx])
        avg_tier = str(tiers[m_idx])
        avg_rank_num = TIER_TO_NUM[avg_tier]
        duration_sec = int(durations[m_idx])
        duration_min = duration_sec / 60.0
        days_ago = (end_date - match_date).days
        patch = "14.24" if days_ago < 30 else ("14.23" if days_ago < 60 else "14.22")

        team100, team200 = [], []
        for role in ROLES:
            pool = champ_by_role[role]
            ia, ib = rng.choice(len(pool), size=2, replace=False)
            team100.append(pool[ia])
            team200.append(pool[ib])

        def _team_logit(team: list[tuple[Any, ...]], opp: list[tuple[Any, ...]]) -> tuple[float, list[int]]:
            logit = 0.0
            games_list = []
            for i, c in enumerate(team):
                cid, _, _, arch, base_wr, shape, blind_r, m_gain, _ = c
                logit += base_wr
                # Curve effect at game end
                logit += _curve_velocity(shape, int(round(duration_min))) * 18.0
                gp = int(np.clip(np.exp(rng.normal(2.8, 1.35)), 1, 450))
                games_list.append(gp)
                logit += m_gain * np.log1p(gp) * 0.35
                # Direct lane counter + cross-role interactions
                logit += ctr_bonus.get((cid, opp[i][0]), 0.0)
                for j in range(5):
                    if j != i:
                        logit += ctr_bonus.get((cid, opp[j][0]), 0.0) * 0.35
                for j in range(i + 1, 5):
                    logit += syn_bonus.get((cid, team[j][0]), 0.0)
                    if arch == team[j][3]:
                        logit += 0.025
                logit += rng.normal(0.0, blind_r * 0.04)
            return logit, games_list

        l100, g100 = _team_logit(team100, team200)
        l200, g200 = _team_logit(team200, team100)
        win100 = bool(rng.random() < float(_sigmoid(l100 - l200)))
        matches_rows.append((match_id, match_date, patch, region, avg_tier, avg_rank_num, duration_sec, 100 if win100 else 200))

        def _tags(team: list[tuple[Any, ...]]) -> tuple[bool, bool, bool]:
            tank_cnt = sum(1 for c in team if c[8] in ("tank", "tank_sup", "bruiser"))
            ap_cnt = sum(1 for c in team if c[8] in ("mage", "ap_carry", "enchanter"))
            heal_cnt = sum(1 for c in team if c[0] in (266, 36, 16, 2, 117))
            return (tank_cnt >= 3, ap_cnt >= 2, heal_cnt >= 1)

        t100_armor, t100_ap, t100_heal = _tags(team100)
        t200_armor, t200_ap, t200_heal = _tags(team200)

        # Synergy pairs (all 10 ally pairs per team)
        for team, w_flag in ((team100, 1 if win100 else 0), (team200, 0 if win100 else 1)):
            for i in range(5):
                for j in range(i + 1, 5):
                    ca, cb = team[i], team[j]
                    for k in (
                        (match_date, region, avg_tier, ca[0], ca[2], cb[0], cb[2], "synergy"),
                        (match_date, region, avg_tier, cb[0], cb[2], ca[0], ca[2], "synergy"),
                    ):
                        acc = pair_accum.get(k)
                        if acc is None:
                            pair_accum[k] = [1, w_flag, avg_rank_num]
                        else:
                            acc[0] += 1; acc[1] += w_flag; acc[2] += avg_rank_num

        # ALL 5x5 opposing-role pairs for cross-role blindability (MachineLoLing 5-role risk!)
        for a in team100:
            for b in team200:
                w1 = 1 if win100 else 0
                ka = (match_date, region, avg_tier, a[0], a[2], b[0], b[2], "counter")
                kb = (match_date, region, avg_tier, b[0], b[2], a[0], a[2], "counter")
                for k, w in ((ka, w1), (kb, 1 - w1)):
                    acc = pair_accum.get(k)
                    if acc is None:
                        pair_accum[k] = [1, w, avg_rank_num]
                    else:
                        acc[0] += 1; acc[1] += w; acc[2] += avg_rank_num

        base_gdiff_end = (1.0 if win100 else -1.0) * abs(rng.normal(4200, 2600))
        for team_id, team, g_list, is_win, enemy_armor, enemy_ap, enemy_heal in (
            (100, team100, g100, win100, t200_armor, t200_ap, t200_heal),
            (200, team200, g200, not win100, t100_armor, t100_ap, t100_heal),
        ):
            sign = 1.0 if team_id == 100 else -1.0
            for idx, c in enumerate(team):
                cid, cname, role, _, _, shape, _, _, pool_type = c
                gp = g_list[idx]
                mastery_pts = int(gp * rng.uniform(550, 950))
                k = int(np.clip(rng.normal(6.5 if is_win else 3.8, 2.8), 0, 22))
                d = int(np.clip(rng.normal(3.6 if is_win else 6.4, 2.4), 0, 18))
                a = int(np.clip(rng.normal(8.8 if is_win else 5.2, 4.0), 0, 28))
                gold = int(np.clip(duration_min * (410 if is_win else 340) + rng.normal(0, 900), 4000, 24000))
                cs = int(np.clip(duration_min * (6.8 if role != "SUPPORT" else 1.2) + rng.normal(0, 22), 10, 420))
                ks = int(rng.choice(KEYSTONE_POOLS[pool_type]))
                sec_tree = int(rng.choice(SECONDARY_TREES))
                part_rows.append((
                    match_id, match_date, region, avg_tier, team_id, f"puuid_{m_idx}_{team_id}_{idx}",
                    cid, cname, role, is_win, k, d, a, gold, cs, ks, sec_tree, mastery_pts, gp,
                    enemy_armor, enemy_ap, enemy_heal,
                ))

                pool = ITEM_POOLS[pool_type]
                max_completed = int(np.clip(round((duration_min - 8) / 6.2), 2, 5))
                start_item = int(rng.choice(pool["starting"]))
                boots_item = int(rng.choice(pool["boots"]))
                comp_choices = list(rng.choice(pool["items"], size=min(max_completed, len(pool["items"])), replace=False))
                slot_items = [(0, start_item, 0.2), (1, boots_item, float(rng.uniform(7.5, 13.5)))]
                for s_i, iid in enumerate(comp_choices):
                    ts = float(np.clip(11.5 + s_i * 5.8 + rng.normal(0, 1.4), 9.0, duration_min - 0.5))
                    slot_items.append((2 + s_i, int(iid), ts))

                for slot_idx, iid, ts_min in slot_items:
                    frac = np.clip(ts_min / max(duration_min, 1.0), 0.05, 0.98)
                    # Model Jalovaara Initial WP W selection bias (win-more items bought when ahead)
                    bias_shift = 950.0 if iid in WIN_MORE_ITEMS else (-450.0 if iid in DEFENSIVE_ITEMS else 0.0)
                    gdiff = sign * base_gdiff_end * (frac ** 1.15) + bias_shift + float(rng.normal(0, 950))
                    xdiff = gdiff * 0.58 + float(rng.normal(0, 420))
                    odiff = np.clip(gdiff / 2200.0 + float(rng.normal(0, 0.6)), -5, 5)
                    ctx_edge = 0.0
                    if iid in ANTI_TANK_ITEMS and enemy_armor:
                        ctx_edge += 0.024
                    if iid in ANTI_AP_ITEMS and enemy_ap:
                        ctx_edge += 0.022
                    if iid in ANTI_HEAL_ITEMS and enemy_heal:
                        ctx_edge += 0.026
                    if iid in WIN_MORE_ITEMS and gdiff >= 1000:
                        ctx_edge += 0.014
                    if iid in DEFENSIVE_ITEMS and gdiff <= -1000:
                        ctx_edge += 0.018
                    ctx_edge += ((iid % 17) - 8) * 0.0020
                    ctx = "ahead" if gdiff >= 1000 else ("behind" if gdiff <= -1000 else "even")
                    wp_b = float(np.clip(_sigmoid(gdiff / 3400.0 + xdiff / 3800.0 + odiff * 0.25), 0.05, 0.95))
                    wp_a = float(np.clip(wp_b + ctx_edge + rng.normal(0, 0.01), 0.04, 0.96))
                    item_rows.append((
                        match_id, match_date, region, avg_tier, cid, role, iid, slot_idx,
                        round(ts_min, 2), ctx, enemy_armor, enemy_ap, enemy_heal,
                        round(gdiff, 1), round(xdiff, 1), round(odiff, 2), avg_rank_num,
                        round(wp_b, 4), round(wp_a, 4), round(wp_a - wp_b, 4), is_win,
                    ))

                # Scaling minute samples with MachineLoLing 2026 ΔWP/min velocity
                for minute in (10, 15, 20, 25, 30, 35, 40):
                    if minute > duration_min + 2:
                        continue
                    frac = np.clip(minute / max(duration_min, 1.0), 0.1, 1.0)
                    gdiff = sign * base_gdiff_end * frac + float(rng.normal(0, 1100))
                    xdiff = gdiff * 0.56 + float(rng.normal(0, 500))
                    wp_t = float(np.clip(_sigmoid(gdiff / 3500.0 + xdiff / 4000.0), 0.05, 0.95))
                    vel = _curve_velocity(shape, minute) + float(rng.normal(0, 0.004))
                    wp_next = float(np.clip(wp_t + vel, 0.04, 0.96))
                    res = (1.0 if is_win else 0.0) - wp_t + vel * 2.5
                    scaling_rows.append((
                        match_id, match_date, region, avg_tier, cid, role, minute,
                        round(gdiff, 1), round(xdiff, 1), avg_rank_num,
                        round(wp_t, 4), round(wp_next, 4), round(wp_next - wp_t, 4),
                        round(wp_t, 4), 1.0 if is_win else 0.0, round(res, 4),
                    ))

    df_matches = pd.DataFrame(matches_rows, columns=[
        "match_id", "match_date", "patch", "region", "avg_tier", "avg_rank_num", "duration_sec", "winning_team",
    ])
    df_parts = pd.DataFrame(part_rows, columns=[
        "match_id", "match_date", "region", "avg_tier", "team_id", "puuid", "champion_id", "champion_name",
        "role", "win", "kills", "deaths", "assists", "gold_earned", "cs", "keystone_id", "secondary_tree_id",
        "mastery_points", "champ_games_played", "enemy_armor_heavy", "enemy_ap_heavy", "enemy_healing_heavy",
    ])
    df_items = pd.DataFrame(item_rows, columns=[
        "match_id", "match_date", "region", "avg_tier", "champion_id", "role", "item_id", "slot_index",
        "timestamp_min", "game_state_context", "enemy_armor_heavy", "enemy_ap_heavy", "enemy_healing_heavy",
        "gold_diff", "xp_diff", "obj_diff", "avg_rank_num", "wp_before", "wp_after", "wpa", "win",
    ])
    df_scaling = pd.DataFrame(scaling_rows, columns=[
        "match_id", "match_date", "region", "avg_tier", "champion_id", "role", "minute",
        "gold_diff", "xp_diff", "avg_rank_num", "wp_t", "wp_t_plus_1", "delta_wp_per_min",
        "expected_wp", "actual_win", "causal_power_residual",
    ])
    pair_rows = [(*k, int(v[0]), int(v[1]), float(v[2])) for k, v in pair_accum.items()]
    df_pairs = pd.DataFrame(pair_rows, columns=[
        "match_date", "region", "avg_tier", "champ_a", "role_a", "champ_b", "role_b",
        "relation", "games", "wins", "elo_sum",
    ])
    return {
        "matches": df_matches,
        "participants": df_parts,
        "item_events_scored": df_items,
        "scaling_minute_scored": df_scaling,
        "pair_stats_daily": df_pairs,
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    # Drop & recreate tables so schema upgrades apply cleanly
    import duckdb
    with duckdb.connect(str(settings.resolved_duckdb_path)) as con:
        for t in ("matches", "participants", "item_events_scored", "scaling_minute_scored", "pair_stats_daily"):
            con.execute(f"DROP TABLE IF EXISTS {t}")

    logger.info("Generating upgraded 90-day multi-region demo dataset (with 5x5 cross-role pairs & ΔWP/min)...")
    tables = generate_demo_data(n_matches=8000, days=90, seed=42)
    repo = DuckDBRepository(str(settings.resolved_duckdb_path))
    pdir = settings.resolved_parquet_dir / "demo"
    pdir.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        repo.replace_table(name, df)
        df.to_parquet(pdir / f"{name}.parquet", index=False)
        logger.info("Loaded table %s: %d rows", name, len(df))


if __name__ == "__main__":
    main()
