"""Unit and integration tests for League Meta Lab backend."""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from app.analytics.interactions import compute_blindability_details, compute_regularized_pairs
from app.analytics.mastery import compute_mastery_curve
from app.analytics.scaling import compute_scaling_curve
from app.analytics.spectral import compute_spectral_topology, recommend_draft_picks
from app.analytics.wpa import aggregate_item_slots, aggregate_item_slots_conditioned
from app.cache import clear_caches, pair_bundle_cache
from app.config import get_settings
from app.main import app
from app.storage.repository import QueryFilters, get_repository


@pytest.fixture(scope="module")
def client() -> TestClient:
    with TestClient(app) as c:
        yield c


def test_health(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_auth_gate_blocks_unauthenticated(client: TestClient) -> None:
    r = client.get("/api/v1/meta")
    assert r.status_code == 401

    bad = client.post("/api/auth/login", json={"password": "wrong-password"})
    assert bad.status_code == 401


def test_auth_login_and_meta_range(client: TestClient) -> None:
    settings = get_settings()
    ok = client.post("/api/auth/login", json={"password": settings.auth_password})
    assert ok.status_code == 200
    assert ok.json()["authenticated"] is True

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["authenticated"] is True

    # Query >30 day calendar window (60 days)
    clear_caches()
    assert len(pair_bundle_cache) == 0
    end = dt.date.today()
    start = end - dt.timedelta(days=60)
    r = client.get(f"/api/v1/meta?start_date={start}&end_date={end}&tier=ALL&region=ALL")
    assert r.status_code == 200
    data = r.json()
    assert len(data["champions"]) >= 20
    assert data["total_matches_sampled"] > 0
    assert all(0.0 < c["role_share"] <= 100.0 for c in data["champions"])
    assert len(pair_bundle_cache) >= 1

    meta_info = client.get("/api/v1/filters/metadata")
    assert meta_info.status_code == 200
    assert meta_info.json()["data_source"] in ("demo", "live")


def test_champion_detail_and_contextual_wpa(client: TestClient) -> None:
    # Aatrox (266)
    r_all = client.get("/api/v1/champions/266?context=all")
    assert r_all.status_code == 200
    d = r_all.json()
    assert d["champion"]["id"] == 266
    assert len(d["item_slots"]) >= 3
    # Ensure Lolalytics-style slots exist and no time row is returned
    labels = [s["slot_label"] for s in d["item_slots"]]
    assert "Starting" in labels
    assert "Boots" in labels
    assert "Item 1" in labels
    for slot in d["item_slots"]:
        for item in slot["items"]:
            assert "wpa" in item
            assert "initial_wp" in item
            assert "avg_time" not in item

    assert "counter_risk_pct" in d["champion"]
    assert "true_spread_pct" in d["champion"]
    assert len(d["champion"]["role_spreads"]) == 5
    assert "offlane_counters" in d
    assert len(d["offlane_counters"]) == 4
    assert all(row["role"] != d["champion"]["role"].upper() for row in d["offlane_counters"])
    role_dist = d["role_distribution"]
    assert len(role_dist) >= 1
    for rr in role_dist:
        assert {"role", "games", "pick_share", "win_rate"}.issubset(rr.keys())
        assert rr["games"] > 0
        assert 0.0 <= rr["pick_share"] <= 100.0
        assert 0.0 <= rr["win_rate"] <= 100.0
    assert 99.0 <= sum(rr["pick_share"] for rr in role_dist) <= 101.0
    assert len(d["scaling"]["points"]) >= 3
    assert "power_per_min" in d["scaling"]["points"][0]
    assert len(d["mastery"]["buckets"]) >= 1

    valid_statuses = {"strong", "weak", "neutral", "low_sample"}
    runes = d["runes"]
    assert len(runes["primary_trees"]) == 5
    assert len(runes["secondary_trees_grid"]) == 5
    assert len(runes["stat_shard_grid"]) == 3
    for tree in runes["primary_trees"]:
        assert tree["status"] in valid_statuses
        assert len(tree["slots"]) == 4
        for slot in tree["slots"]:
            for node in slot:
                assert node["status"] in valid_statuses
    for tree in runes["secondary_trees_grid"]:
        assert tree["status"] in valid_statuses
        assert len(tree["slots"]) == 3
    for row in runes["stat_shard_grid"]:
        assert len(row["items"]) == 3
        for shard in row["items"]:
            assert shard["status"] in valid_statuses

    # Contextual WPA filter (valid context + normalization of removed/invalid context)
    r_ahead = client.get("/api/v1/champions/266?context=ahead")
    assert r_ahead.status_code == 200
    assert r_ahead.json()["context"] == "ahead"

    r_unknown = client.get("/api/v1/champions/266?context=vs_tank")
    assert r_unknown.status_code == 200
    assert r_unknown.json()["context"] == "all"


def test_conditional_item_wpa_endpoint(client: TestClient) -> None:
    r_base = client.get("/api/v1/champions/266/items?context=all")
    assert r_base.status_code == 200
    base = r_base.json()
    assert base["champion_id"] == 266
    assert base["context"] == "all"
    assert base["conditioned_matches"] > 0
    assert len(base["item_slots"]) >= 3

    slot2 = next((s for s in base["item_slots"] if s["slot_index"] == 2), None)
    assert slot2 is not None and len(slot2["items"]) >= 1
    first_item_id = slot2["items"][0]["item_id"]

    # Condition on real Item 1 (slot 2), plus ignore malformed tokens safely
    r_cond = client.get(f"/api/v1/champions/266/items?context=all&selected=2:{first_item_id},bad,99:abc")
    assert r_cond.status_code == 200
    cond = r_cond.json()
    assert cond["selected"] == {"2": first_item_id}
    assert 0 < cond["conditioned_matches"] < base["conditioned_matches"]
    assert len(cond["item_slots"]) >= 1
    # Slot 2 itself should remain switchable
    cond_slot2 = next((s for s in cond["item_slots"] if s["slot_index"] == 2), None)
    assert cond_slot2 is not None and len(cond_slot2["items"]) >= 1


def test_matchup_deep_dive(client: TestClient) -> None:
    # Malphite (54) vs Jax (24)
    r = client.get("/api/v1/matchups/54/24")
    assert r.status_code == 200
    d = r.json()
    assert d["champ_a"]["id"] == 54
    assert d["champ_b"]["id"] == 24
    assert "shrunk_delta" in d["summary"]
    assert "points" in d["scaling_a"]
    assert "points" in d["scaling_b"]

    r_roles = client.get("/api/v1/matchups/54/24?role_a=TOP&role_b=TOP")
    assert r_roles.status_code == 200
    assert r_roles.json()["champ_a"]["id"] == 54


def test_spectral_and_draft_recommend(client: TestClient) -> None:
    r = client.get("/api/v1/spectral")
    assert r.status_code == 200
    spec = r.json()
    assert len(spec["nodes"]) >= 20
    assert len(spec["clusters"]) >= 2
    assert all(c["name"].startswith("Group ") for c in spec["clusters"])

    rec = client.post(
        "/api/v1/draft/recommend",
        json={"allies": [157], "enemies": [24], "target_role": "TOP"},
    )
    assert rec.status_code == 200
    recs = rec.json()["recommendations"]
    assert len(recs) >= 1
    assert all(x["champion_id"] not in (157, 24) for x in recs)


def test_direct_analytics_engines() -> None:
    repo = get_repository()
    f = QueryFilters()
    parts = repo.fetch_participants(f)
    pairs = repo.fetch_pair_stats(f)
    syn = compute_regularized_pairs(pairs, parts, "synergy", min_games=5)
    ctr = compute_regularized_pairs(pairs, parts, "counter", min_games=5)
    assert not syn.empty
    assert not ctr.empty
    blind = {k: v["blindability"] for k, v in compute_blindability_details(ctr).items()}
    assert len(blind) >= 20
    topo = compute_spectral_topology(syn, ctr, parts, blind)
    assert len(topo["nodes"]) >= 20
    recs = recommend_draft_picks([222], [89], "SUPPORT", topo, syn, ctr, top_n=5)
    assert len(recs) >= 1

    # Scaling & mastery direct checks
    sc = compute_scaling_curve(repo.fetch_scaling_minutes(f, champion_id=222))
    assert sc["archetype"] in ("Rising", "Falling", "U-Shaped", "Inverted-U", "Flat")
    mc = compute_mastery_curve(repo.fetch_participants(f, champion_id=222))
    assert "mastery_delta" in mc
    slots = aggregate_item_slots(repo.fetch_item_events(f, champion_id=222), min_games=10)
    assert len(slots) >= 2
    cond_slots, cond_count = aggregate_item_slots_conditioned(repo.fetch_item_events(f, champion_id=222), selected=None, min_games=10)
    assert len(cond_slots) == len(slots)
    assert cond_count > 0


def test_draft_blind_safety_unrevealed_spread() -> None:
    import pandas as pd

    def _node(cid: int, role: str, *, blindable: float | None = 50.0) -> dict[str, object]:
        return {
            "champion_id": cid,
            "name": f"Champ{cid}",
            "icon_url": "",
            "role": role,
            "roles": [role],
            "cluster_name": "Group 1",
            "win_rate": 50.0,
            "blindability": blindable,
            "centrality": 50.0,
            "fiedler": 0.0,
            "dim3": 0.0,
        }

    nodes = [
        _node(1, "TOP"),
        _node(2, "JUNGLE"),
        _node(3, "BOT"),
        _node(101, "TOP", blindable=None),
        _node(102, "JUNGLE", blindable=None),
        _node(103, "MID", blindable=None),
        _node(104, "BOT", blindable=None),
        _node(105, "SUPPORT", blindable=None),
    ]
    blind_details = {
        1: {"role_spreads": {"TOP": 1.70, "JUNGLE": 0.30, "MID": 0.30, "BOT": 0.30, "SUPPORT": 0.30}},
        2: {"role_spreads": {"TOP": 0.60, "JUNGLE": 0.60, "MID": 0.60, "BOT": 0.60, "SUPPORT": 0.60}},
        3: {"role_spreads": {"TOP": 0.25, "JUNGLE": 0.25, "MID": 0.25, "BOT": 0.65, "SUPPORT": 0.65}},
    }
    empty = pd.DataFrame()

    # B1 (no enemies): Bot & Jungle have lower 5-role unrevealed spread than Top
    b1 = {
        r["champion_id"]: r["blind_bonus"]
        for r in recommend_draft_picks([], [], "ALL", {"nodes": nodes}, empty, empty, blind_details=blind_details)
    }
    assert b1[3] > b1[1]
    assert b1[2] > b1[1]

    # Enemy Top revealed: Top's remaining unrevealed spread plunges and overtakes Jungle's
    after_top = {
        r["champion_id"]: r["blind_bonus"]
        for r in recommend_draft_picks(
            [], [101], "ALL", {"nodes": nodes}, empty, empty, enemy_roles={101: "TOP"}, blind_details=blind_details
        )
    }
    assert after_top[1] > b1[1] + 0.05
    assert after_top[1] > after_top[2]

    # All 5 enemies revealed: blind_bonus collapses to 0.0
    full_enemy = {
        r["champion_id"]: r["blind_bonus"]
        for r in recommend_draft_picks(
            [],
            [101, 102, 103, 104, 105],
            "ALL",
            {"nodes": nodes},
            empty,
            empty,
            enemy_roles={101: "TOP", 102: "JUNGLE", 103: "MID", 104: "BOT", 105: "SUPPORT"},
            blind_details=blind_details,
        )
    }
    assert all(v == 0.0 for v in full_enemy.values())


def test_reml_matrix_flex_isolation_and_scaling_slope() -> None:
    import pandas as pd

    from app.analytics.interactions import compute_role_spread_matrix
    from app.analytics.scaling import _robust_slope, classify_curve_shape

    # 1. REML role spread matrix must stay well above the 0.10% floor even under pure noise
    rng = __import__("numpy").random.default_rng(7)
    rows = []
    for ra in ("TOP", "JUNGLE", "MID", "BOT", "SUPPORT"):
        for rb in ("TOP", "JUNGLE", "MID", "BOT", "SUPPORT"):
            for ca in range(1, 6):
                for cb in range(10, 22):
                    rows.append({
                        "champ_a": ca,
                        "role_a": ra,
                        "champ_b": cb,
                        "role_b": rb,
                        "games": 30,
                        "expected_wr": 0.5,
                        "raw_delta": float(rng.normal(0.0, 0.08)),
                    })
    mat = compute_role_spread_matrix(pd.DataFrame(rows))
    assert len(mat) == 25
    assert all(v > 0.002 for v in mat.values())
    for (ra, rb), val in mat.items():
        assert abs(val - mat[(rb, ra)]) < 1e-12

    # 2. Flex-role candidate must not inherit its primary-role spread when evaluated off-role
    nodes = [
        {
            "champion_id": 10,
            "name": "FlexChamp",
            "icon_url": "",
            "role": "BOT",
            "roles": ["BOT", "SUPPORT"],
            "cluster_name": "Group 1",
            "win_rate": 50.0,
            "blindability": 50.0,
            "centrality": 50.0,
            "fiedler": 0.0,
            "dim3": 0.0,
        },
        {
            "champion_id": 11,
            "name": "PureSup",
            "icon_url": "",
            "role": "SUPPORT",
            "roles": ["SUPPORT"],
            "cluster_name": "Group 1",
            "win_rate": 50.0,
            "blindability": 50.0,
            "centrality": 50.0,
            "fiedler": 0.0,
            "dim3": 0.0,
        },
    ]
    blind_details = {
        10: {
            "role_spreads": {"TOP": 0.1, "JUNGLE": 0.1, "MID": 0.1, "BOT": 0.1, "SUPPORT": 0.1},
            "role_spreads_by_role": {
                "BOT": {"TOP": 0.1, "JUNGLE": 0.1, "MID": 0.1, "BOT": 0.1, "SUPPORT": 0.1},
                "SUPPORT": {"TOP": 1.2, "JUNGLE": 1.2, "MID": 1.2, "BOT": 1.2, "SUPPORT": 1.2},
            },
        },
        11: {
            "role_spreads": {"TOP": 0.6, "JUNGLE": 0.6, "MID": 0.6, "BOT": 0.6, "SUPPORT": 0.6},
            "role_spreads_by_role": {
                "SUPPORT": {"TOP": 0.6, "JUNGLE": 0.6, "MID": 0.6, "BOT": 0.6, "SUPPORT": 0.6},
            },
        },
    }
    recs = {
        r["champion_id"]: r["blind_bonus"]
        for r in recommend_draft_picks([], [], "SUPPORT", {"nodes": nodes}, pd.DataFrame(), pd.DataFrame(), blind_details=blind_details)
    }
    # Evaluated as SUPPORT, PureSup (0.6%) must beat FlexChamp (1.2%), never FlexChamp's BOT spread (0.1%)
    assert recs[11] > recs[10]

    # 3. _robust_slope must match weighted tertile sign even with a noisy final-point bounce
    falling_pts = [
        {"level": 1, "power_per_min": 0.4, "games": 500},
        {"level": 4, "power_per_min": 0.35, "games": 500},
        {"level": 8, "power_per_min": 0.0, "games": 500},
        {"level": 12, "power_per_min": -0.1, "games": 500},
        {"level": 16, "power_per_min": -0.35, "games": 500},
        {"level": 18, "power_per_min": 0.55, "games": 20},
    ]
    assert classify_curve_shape(falling_pts) == "Falling"
    assert _robust_slope(falling_pts) < 0.0


def test_synergy_role_isolation_flex_gating_and_continuous_scores() -> None:
    import pandas as pd

    from app.analytics.interactions import compute_blindability_details, compute_synergy_team_fit
    from app.analytics.spectral import _participant_maps

    # 1. Draft synergy lookup must respect (cand_role, ally_role) and never leak MID synergy into SUPPORT
    nodes = [
        {
            "champion_id": 1,
            "name": "Annie",
            "icon_url": "",
            "role": "MID",
            "roles": ["MID", "SUPPORT"],
            "cluster_name": "Group 1",
            "win_rate": 50.0,
            "blindability": 50.0,
            "centrality": 50.0,
            "fiedler": 0.0,
            "dim3": 0.0,
        },
        {
            "champion_id": 2,
            "name": "Kaisa",
            "icon_url": "",
            "role": "BOT",
            "roles": ["BOT"],
            "cluster_name": "Group 1",
            "win_rate": 50.0,
            "blindability": 50.0,
            "centrality": 50.0,
            "fiedler": 0.0,
            "dim3": 0.0,
        },
    ]
    syn_df = pd.DataFrame([
        {"champ_a": 1, "role_a": "MID", "champ_b": 2, "role_b": "BOT", "games": 200, "wins": 120, "expected_wr": 0.5, "raw_delta": 0.1, "shrunk_delta": 0.03},
        {"champ_a": 1, "role_a": "SUPPORT", "champ_b": 2, "role_b": "BOT", "games": 200, "wins": 96, "expected_wr": 0.5, "raw_delta": -0.02, "shrunk_delta": -0.005},
    ])
    sup_recs = recommend_draft_picks([2], [], "SUPPORT", {"nodes": nodes}, syn_df, pd.DataFrame(), ally_roles={2: "BOT"})
    assert sup_recs[0]["synergy_score"] < 0.0

    # 2. Flex-role gating rejects low-WR and low-share off-roles
    parts_df = pd.DataFrame([
        {"champion_id": 54, "role": "TOP", "games": 1000, "wins": 510},
        {"champion_id": 54, "role": "SUPPORT", "games": 250, "wins": 115},  # 46% WR (< 51 - 1.5) -> rejected
        {"champion_id": 54, "role": "MID", "games": 250, "wins": 128},      # 51.2% WR & >=15% & >=200 -> accepted
        {"champion_id": 54, "role": "JUNGLE", "games": 80, "wins": 42},     # < 200 games -> rejected
    ])
    _, _, _, flex = _participant_maps(parts_df)
    assert flex[54] == {"TOP", "MID"}

    # 3. Continuous blindability & Team Fit keep prior-only champions at 50 and push high-spread outliers lower
    from app.analytics.interactions import ALL_ROLES

    flat_mat = {(ra, rb): 0.008 for ra in ALL_ROLES for rb in ALL_ROLES}
    rows_ctr = [
        {"champ_a": 1, "role_a": "TOP", "champ_b": cb, "role_b": rb, "games": 60, "wins": 30, "expected_wr": 0.5, "raw_delta": 0.0, "shrunk_delta": 0.0}
        for rb in ALL_ROLES
        for cb in range(10, 12)
    ] + [
        {"champ_a": 2, "role_a": "TOP", "champ_b": cb, "role_b": "TOP", "games": 200, "wins": 100 + (20 if cb % 2 == 0 else -20), "expected_wr": 0.5, "raw_delta": 0.10 if cb % 2 == 0 else -0.10, "shrunk_delta": 0.0}
        for cb in range(10, 18)
    ]
    bd = compute_blindability_details(pd.DataFrame(rows_ctr), role_spread_matrix=flat_mat)
    assert 45.0 <= bd[1]["blindability"] <= 55.0
    assert bd[2]["blindability"] < bd[1]["blindability"] - 20.0
    assert "TOP" in bd[1]["by_role"]
    assert bd[1]["by_role"]["TOP"]["blindability"] == bd[1]["blindability"]

    rows_syn = [
        {"champ_a": 1, "role_a": "BOT", "champ_b": cb, "role_b": "SUPPORT", "games": 60, "wins": 30, "expected_wr": 0.5, "raw_delta": 0.0, "shrunk_delta": 0.0}
        for cb in range(20, 22)
    ] + [
        {"champ_a": 2, "role_a": "BOT", "champ_b": cb, "role_b": "SUPPORT", "games": 200, "wins": 100 + (18 if cb % 2 == 0 else -18), "expected_wr": 0.5, "raw_delta": 0.09 if cb % 2 == 0 else -0.09, "shrunk_delta": 0.0}
        for cb in range(20, 28)
    ]
    tf = compute_synergy_team_fit(pd.DataFrame(rows_syn), synergy_role_matrix=flat_mat)
    assert 45.0 <= tf[1] <= 55.0
    assert tf[2] < tf[1] - 20.0


def test_mastery_cache_persistence_and_ttl(tmp_path: object) -> None:
    import time
    from pathlib import Path

    from app.ingestion.riot_client import MasteryCache

    assert isinstance(tmp_path, Path)
    db_path = tmp_path / "mastery_cache.sqlite"
    cache = MasteryCache(db_path, ttl_sec=10, max_mem_entries=2)
    assert cache.get("p1") is None
    cache.put("p1", {107: 42_000, 266: 12_300})
    cache.put("p2", {81: 5_000})
    cache.put("p3", {222: 9_000})  # evicts p1 from RAM, still persisted in SQLite
    cache.close()

    reloaded = MasteryCache(db_path, ttl_sec=10, max_mem_entries=2)
    p1 = reloaded.get("p1")
    assert p1 is not None
    assert p1[107] == 42_000
    assert p1.get(999, 0) == 0  # unplayed champion distinguishes from uncached None

    # Verify compressed BLOB storage AND transparent reading of legacy uncompressed JSON text rows
    raw_row = reloaded._conn.execute("SELECT payload FROM player_mastery WHERE puuid = 'p1'").fetchone()
    assert raw_row is not None and isinstance(raw_row[0], bytes)
    reloaded._conn.execute(
        "INSERT OR REPLACE INTO player_mastery (puuid, fetched_at, payload) VALUES (?, ?, ?)",
        ("legacy_p", int(time.time()), '{"107": 77777}'),
    )
    reloaded._conn.commit()
    legacy = reloaded.get("legacy_p")
    assert legacy == {107: 77777}

    # Force expiry and verify prune_expired cleans both RAM and SQLite
    assert reloaded._conn is not None
    reloaded._conn.execute("UPDATE player_mastery SET fetched_at = ? WHERE puuid = 'p2'", (int(time.time()) - 100,))
    reloaded._conn.commit()
    assert reloaded.get("p2") is None
    assert reloaded.prune_expired() >= 1
    reloaded.close()


def test_regularized_pairs_noise_var_dof_adjustment() -> None:
    import pandas as pd

    parts_df = pd.DataFrame([
        {"champion_id": 1, "role": "TOP", "games": 200, "wins": 100},
        {"champion_id": 2, "role": "TOP", "games": 200, "wins": 100},
    ])
    pair_df = pd.DataFrame([
        {"champ_a": 1, "role_a": "TOP", "champ_b": 2, "role_b": "TOP", "relation": "counter", "games": 50, "wins": 25},
        {"champ_a": 2, "role_a": "TOP", "champ_b": 1, "role_b": "TOP", "relation": "counter", "games": 50, "wins": 25},
    ])
    out = compute_regularized_pairs(pair_df, parts_df, "counter", min_games=5)
    assert "noise_var" in out.columns
    naive = 0.25 / 50.0
    assert all(float(v) < naive * 0.75 for v in out["noise_var"])


def test_expand_tiers_bracket_groups() -> None:
    from app.storage.repository import expand_tiers

    assert expand_tiers("IRON-SILVER") == ["IRON", "BRONZE", "SILVER"]
    assert expand_tiers("GOLD-PLATINUM") == ["GOLD", "PLATINUM"]
    assert expand_tiers("EMERALD+") == ["EMERALD", "DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER"]


def test_token_bucket_shared_backoff() -> None:
    import asyncio
    import time

    from app.ingestion.riot_client import TokenBucket

    async def _run() -> float:
        bucket = TokenBucket(rate_per_sec=100.0, capacity=10.0)
        await bucket.backoff(0.12)
        t0 = time.monotonic()
        await bucket.acquire()
        return time.monotonic() - t0

    elapsed = asyncio.run(_run())
    assert elapsed >= 0.09


def test_wpa_oof_slot_centering() -> None:
    import numpy as np
    import pandas as pd

    from app.analytics.wpa import fit_wpa_oof_models, score_item_wpa_oof

    rng = np.random.default_rng(11)
    n = 160
    df = pd.DataFrame({
        "match_id": [f"M{i}" for i in range(n)],
        "timestamp_min": rng.uniform(5.0, 30.0, size=n),
        "gold_diff": rng.normal(0.0, 1500.0, size=n),
        "xp_diff": rng.normal(0.0, 1000.0, size=n),
        "obj_diff": rng.integers(-2, 3, size=n),
        "avg_rank_num": np.full(n, 5.0),
        "turret_diff": rng.integers(-2, 3, size=n),
        "dragon_diff": rng.integers(-1, 2, size=n),
        "baron_diff": np.zeros(n),
        "grub_diff": np.zeros(n),
        "player_gold_diff": rng.normal(0.0, 500.0, size=n),
        "player_xp_diff": rng.normal(0.0, 400.0, size=n),
        "slot_index": np.where(np.arange(n) % 2 == 0, 2, 3),
        "win": rng.integers(0, 2, size=n),
    })
    models, slot_means = fit_wpa_oof_models(df, n_folds=4)
    assert len(models) == 4
    assert 2 in slot_means and 3 in slot_means
    scored = score_item_wpa_oof(df.copy(), models, slot_means=slot_means)
    assert abs(float(scored.loc[scored["slot_index"] == 2, "wpa"].mean())) < 1e-3
    assert abs(float(scored.loc[scored["slot_index"] == 3, "wpa"].mean())) < 1e-3


def test_replace_partition_validation() -> None:
    import pandas as pd

    from app.storage.repository import BigQueryRepository

    repo = BigQueryRepository.__new__(BigQueryRepository)
    with pytest.raises(ValueError, match="Unsupported partition table"):
        repo.replace_partition("participants", "2026-12-31", pd.DataFrame())
    with pytest.raises(ValueError, match="Invalid partition date format"):
        repo.replace_partition("item_events_scored", "2026/12/31", pd.DataFrame())


def test_gcs_swr_serves_stale_snapshot_immediately_and_refreshes_once(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    import time

    import app.cache as cache_mod

    local_cache: cache_mod.TTLCache[dict[str, object]] = cache_mod.TTLCache(max_size=4, ttl_seconds=60.0)
    stale_payload = {"champions": [{"champion_id": 1}], "total_matches_sampled": 10}
    fresh_payload = {"champions": [{"champion_id": 1}, {"champion_id": 2}], "total_matches_sampled": 20}
    refresh_done = threading.Event()
    compute_calls = 0
    written: list[tuple[str, dict[str, object]]] = []

    monkeypatch.setattr(cache_mod, "read_gcs_snapshot", lambda _name: (stale_payload, 7200.0))

    def _fake_write(name: str, payload: dict[str, object]) -> None:
        written.append((name, payload))
        refresh_done.set()

    monkeypatch.setattr(cache_mod, "_write_gcs_snapshot", _fake_write)

    def _slow_compute() -> dict[str, object]:
        nonlocal compute_calls
        compute_calls += 1
        time.sleep(0.05)
        return fresh_payload

    t0 = time.monotonic()
    res = cache_mod.get_with_gcs_swr(local_cache, "k", "meta_test.json", stale_after_sec=1200.0, compute=_slow_compute)
    elapsed = time.monotonic() - t0
    assert res == stale_payload
    assert elapsed < 0.04  # Returned immediately without waiting for slow compute
    assert refresh_done.wait(timeout=2.0)
    assert compute_calls == 1
    assert local_cache.get("k") == fresh_payload
    assert written == [("meta_test.json", fresh_payload)]


def test_summary_aggregators_match_raw_functions() -> None:
    from app.analytics.mastery import compute_mastery_curve_from_summary
    from app.analytics.wpa import (
        aggregate_item_slots_from_summary,
        aggregate_rune_wpa,
        aggregate_rune_wpa_from_summary,
    )

    repo = get_repository()
    f = QueryFilters()
    cid = 266

    # 1. Item slots summary vs raw item events (all & ahead)
    raw_items = repo.fetch_item_events(f, champion_id=cid)
    sum_items = repo.fetch_item_slot_summary(f, champion_id=cid)
    slots_raw = aggregate_item_slots(raw_items, min_games=10)
    slots_sum = aggregate_item_slots_from_summary(sum_items, context="all", min_games=10)
    assert [s["slot_index"] for s in slots_raw] == [s["slot_index"] for s in slots_sum]
    for sr, ss in zip(slots_raw, slots_sum, strict=True):
        assert sr["total_games"] == ss["total_games"]
        assert [i["item_id"] for i in sr["items"]] == [i["item_id"] for i in ss["items"]]
        for ir, isum in zip(sr["items"], ss["items"], strict=True):
            assert ir["games"] == isum["games"]
            assert abs(ir["wpa"] - isum["wpa"]) <= 0.02
            assert abs(ir["initial_wp"] - isum["initial_wp"]) <= 0.02
            assert abs(ir["win_rate"] - isum["win_rate"]) <= 0.02

    ahead_raw = aggregate_item_slots(raw_items[raw_items["game_state_context"] == "ahead"], min_games=10)
    ahead_sum = aggregate_item_slots_from_summary(sum_items, context="ahead", min_games=10)
    assert [s["slot_index"] for s in ahead_raw] == [s["slot_index"] for s in ahead_sum]

    # 2. Rune summary vs raw participants
    raw_parts = repo.fetch_participants(f, champion_id=cid)
    sum_runes = repo.fetch_rune_summary(f, champion_id=cid)
    runes_raw = aggregate_rune_wpa(raw_parts)
    total_g = len(raw_parts)
    base_wr = float(raw_parts["win"].astype(float).mean())
    runes_sum = aggregate_rune_wpa_from_summary(sum_runes, total_g, base_wr)
    assert runes_raw["keystones"] == runes_sum["keystones"]
    assert runes_raw["primary_trees"] == runes_sum["primary_trees"]
    assert runes_raw["secondary_trees_grid"] == runes_sum["secondary_trees_grid"]
    assert runes_raw["stat_shard_grid"] == runes_sum["stat_shard_grid"]

    # 3. Mastery summary vs raw participants
    mc_raw = compute_mastery_curve(raw_parts)
    mc_sum = compute_mastery_curve_from_summary(repo.fetch_mastery_summary(f), cid)
    assert mc_raw == mc_sum


def test_role_scoped_pairs_and_meta_consistency(client: TestClient) -> None:
    import pandas as pd

    from app.analytics.interactions import format_champion_pairs

    # 1. Jungle lane counters must NEVER leak Top lane matchups, and Jungle synergies must NEVER include other Junglers
    ctr_df = pd.DataFrame([
        # Sion TOP vs Teemo TOP (huge spread, must NOT appear when viewing Sion JUNGLE)
        {"champ_a": 14, "role_a": "TOP", "champ_b": 17, "role_b": "TOP", "games": 500, "wins": 300, "expected_wr": 0.5, "raw_delta": 0.10, "shrunk_delta": 0.04},
        # Sion JUNGLE vs Lee Sin JUNGLE (must appear for Sion JUNGLE)
        {"champ_a": 14, "role_a": "JUNGLE", "champ_b": 64, "role_b": "JUNGLE", "games": 400, "wins": 220, "expected_wr": 0.5, "raw_delta": 0.05, "shrunk_delta": 0.015},
    ])
    syn_df = pd.DataFrame([
        # Sion TOP + Lillia JUNGLE synergy (must NOT appear when viewing Sion JUNGLE)
        {"champ_a": 14, "role_a": "TOP", "champ_b": 876, "role_b": "JUNGLE", "games": 420, "wins": 260, "expected_wr": 0.5, "raw_delta": 0.12, "shrunk_delta": 0.03},
        # Noisy same-role JUNGLE + JUNGLE synergy (must be excluded for JUNGLE)
        {"champ_a": 14, "role_a": "JUNGLE", "champ_b": 234, "role_b": "JUNGLE", "games": 10, "wins": 8, "expected_wr": 0.5, "raw_delta": 0.30, "shrunk_delta": 0.02},
        # Valid Sion JUNGLE + Orianna MID synergy
        {"champ_a": 14, "role_a": "JUNGLE", "champ_b": 61, "role_b": "MID", "games": 300, "wins": 170, "expected_wr": 0.5, "raw_delta": 0.067, "shrunk_delta": 0.01},
    ])
    jg_strong, _ = format_champion_pairs(ctr_df, 14, limit=8, same_role_only=True, my_role="JUNGLE")
    assert [r["champion_id"] for r in jg_strong] == [64]
    assert jg_strong[0]["role"] == "JUNGLE"

    jg_syn, _ = format_champion_pairs(syn_df, 14, limit=8, same_role_only=False, my_role="JUNGLE")
    assert [r["champion_id"] for r in jg_syn] == [61]
    assert jg_syn[0]["role"] == "MID"

    # 2. Main table ALL-roles row matches champion detail PRIMARY & explicit role identically
    meta = client.get("/api/v1/meta?role=ALL").json()["champions"]
    sample = meta[0]
    cid, primary_role = sample["champion_id"], sample["role"]
    d_primary = client.get(f"/api/v1/champions/{cid}?role=PRIMARY").json()
    d_explicit = client.get(f"/api/v1/champions/{cid}?role={primary_role}").json()
    assert d_primary["champion"]["active_role"] == primary_role
    assert d_primary["champion"]["win_rate"] == sample["win_rate"]
    assert d_primary["champion"]["games"] == sample["games"]
    assert d_explicit["champion"]["win_rate"] == sample["win_rate"]
    assert d_explicit["champion"]["games"] == sample["games"]
    # Offlane counters exclude primary_role; lane counters include ONLY primary_role
    assert all(row["role"] != primary_role for row in d_explicit["offlane_counters"])
    assert all(row["role"] == primary_role for row in d_explicit["counters_strong"])
    assert all(row["role"] == primary_role for row in d_explicit["counters_weak"])
    assert all(row["role"] != primary_role for row in d_explicit["synergies"])
