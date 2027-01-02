"""Unit and integration tests for League Meta Lab backend."""

from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import app.api.auth as auth_mod
import app.cache as cache_mod
import app.ingestion.riot_client as riot_client_mod
from app.analytics.interactions import (
    ALL_ROLES,
    compute_blindability_details,
    compute_regularized_pairs,
    compute_role_spread_matrix,
    compute_synergy_team_fit_details,
    format_champion_pairs,
)
from app.analytics.mastery import compute_mastery_curve, compute_mastery_curve_from_summary
from app.analytics.scaling import classify_curve_shape, compute_scaling_curve, compute_scaling_curve_from_aggs
from app.analytics.spectral import compute_spectral_topology, recommend_draft_picks
from app.analytics.wpa import (
    SLOT_LABELS,
    aggregate_item_slots,
    aggregate_item_slots_conditioned,
    aggregate_item_slots_from_summary,
    aggregate_rune_wpa,
    aggregate_rune_wpa_from_summary,
    fit_wpa_oof_models,
    score_item_wpa_oof,
)
from app.api.auth import COOKIE_NAME
from app.config import Settings, get_settings
from app.ddragon import STAT_SHARD_GRID, ddragon
from app.ingestion.riot_client import MasteryCache, TokenBucket
from app.main import app
from app.storage.repository import (
    TIER_GROUPS,
    TIER_ORDER,
    BigQueryRepository,
    QueryFilters,
    expand_tiers,
    get_repository,
)


@pytest.fixture
def anon_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Fresh unauthenticated client with deterministic auth settings enabled."""
    base = get_settings()
    auth_settings = Settings(
        **{**base.model_dump(), "disable_auth": False, "cookie_secure": False},
    )
    monkeypatch.setattr(auth_mod, "get_settings", lambda: auth_settings)
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="module")
def authed_client() -> Iterator[TestClient]:
    """Authenticated client usable by any API test regardless of execution order."""
    with TestClient(app) as client:
        resp = client.post("/api/auth/login", json={"password": get_settings().auth_password})
        assert resp.status_code == 200
        yield client


@pytest.fixture(scope="module")
def sample_champion(authed_client: TestClient) -> dict[str, object]:
    """Highest-sample champion from the active dataset so tests avoid hard-coded IDs and sparse outliers."""
    resp = authed_client.get("/api/v1/meta?role=ALL")
    assert resp.status_code == 200
    champions: list[dict[str, object]] = resp.json()["champions"]
    assert champions
    best = max(champions, key=lambda c: int(str(c["games"])))
    return dict(best)


def _make_spectral_node(
    cid: int,
    role: str,
    *,
    blindable: float | None = 50.0,
    roles: list[str] | None = None,
) -> dict[str, object]:
    return {
        "champion_id": cid,
        "name": f"Champ{cid}",
        "icon_url": "",
        "role": role,
        "roles": roles or [role],
        "cluster_name": "Cluster A",
        "win_rate": 50.0,
        "blindability": blindable,
        "centrality": 50.0,
        "fiedler": 0.0,
        "dim3": 0.0,
    }


# ---------------------------------------------------------------------------
# Auth & API Contracts
# ---------------------------------------------------------------------------


def test_health_endpoint_reports_ok(anon_client: TestClient) -> None:
    resp = anon_client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_auth_gate_blocks_unauthenticated_and_rejects_invalid_password(anon_client: TestClient) -> None:
    assert anon_client.get("/api/v1/meta").status_code == 401
    assert anon_client.get("/api/auth/me").json()["authenticated"] is False

    bad = anon_client.post("/api/auth/login", json={"password": f"{get_settings().auth_password}-wrong"})
    assert bad.status_code == 401
    assert anon_client.get("/api/auth/me").json()["authenticated"] is False

    # Forged session cookie must also be rejected
    anon_client.cookies.set(COOKIE_NAME, "9999999999.forgedsignature")
    assert anon_client.get("/api/v1/meta").status_code == 401


def test_auth_login_and_logout_toggle_session(anon_client: TestClient) -> None:
    ok = anon_client.post("/api/auth/login", json={"password": get_settings().auth_password})
    assert ok.status_code == 200
    assert ok.json()["authenticated"] is True
    assert anon_client.get("/api/auth/me").json()["authenticated"] is True
    assert anon_client.get("/api/v1/filters/metadata").status_code == 200

    out = anon_client.post("/api/auth/logout")
    assert out.status_code == 200
    assert out.json()["authenticated"] is False
    assert anon_client.get("/api/v1/meta").status_code == 401


def test_meta_endpoint_supports_wide_date_range_and_returns_valid_overview(authed_client: TestClient) -> None:
    meta_info_resp = authed_client.get("/api/v1/filters/metadata")
    assert meta_info_resp.status_code == 200
    meta_info = meta_info_resp.json()
    assert meta_info["data_source"] in ("demo", "live")
    end_date = dt.date.fromisoformat(str(meta_info["max_date"])[:10])
    min_date = dt.date.fromisoformat(str(meta_info["min_date"])[:10])
    start_date = end_date - dt.timedelta(days=60)

    resp = authed_client.get(f"/api/v1/meta?start_date={start_date}&end_date={end_date}&tier=ALL&region=ALL")
    assert resp.status_code == 200
    data = resp.json()
    champions = data["champions"]
    assert champions
    assert data["total_matches_sampled"] > 0
    assert all(0.0 < c["role_share"] <= 100.0 for c in champions)
    assert all(0.0 <= c["win_rate"] <= 100.0 for c in champions)

    # Verify date filtering is actually honored when dataset spans multiple days
    if end_date > min_date:
        narrow = authed_client.get(f"/api/v1/meta?start_date={end_date}&end_date={end_date}&tier=ALL&region=ALL")
        assert narrow.status_code == 200
        assert narrow.json()["total_matches_sampled"] < data["total_matches_sampled"]


def test_meta_primary_role_stats_match_champion_detail_endpoint(
    authed_client: TestClient,
    sample_champion: dict[str, object],
) -> None:
    cid = sample_champion["champion_id"]
    primary_role = str(sample_champion["role"])

    d_primary = authed_client.get(f"/api/v1/champions/{cid}?role=PRIMARY").json()
    d_explicit = authed_client.get(f"/api/v1/champions/{cid}?role={primary_role}").json()

    assert d_primary["champion"]["active_role"] == primary_role
    assert d_primary["champion"]["win_rate"] == sample_champion["win_rate"]
    assert d_primary["champion"]["games"] == sample_champion["games"]
    assert d_explicit["champion"]["win_rate"] == sample_champion["win_rate"]
    assert d_explicit["champion"]["games"] == sample_champion["games"]

    assert d_explicit["offlane_counters"]
    assert all(row["role"] != primary_role for row in d_explicit["offlane_counters"])
    assert d_explicit["counters_strong"] or d_explicit["counters_weak"]
    assert all(row["role"] == primary_role for row in d_explicit["counters_strong"])
    assert all(row["role"] == primary_role for row in d_explicit["counters_weak"])
    assert d_explicit["synergies"] or d_explicit["anti_synergies"]
    assert all(row["role"] != primary_role for row in d_explicit["synergies"])
    assert all(row["role"] != primary_role and row["delta"] < 0 for row in d_explicit["anti_synergies"])


def test_champion_detail_returns_role_scoped_analytics_contract(
    authed_client: TestClient,
    sample_champion: dict[str, object],
) -> None:
    cid = sample_champion["champion_id"]
    resp = authed_client.get(f"/api/v1/champions/{cid}?role=PRIMARY&context=all")
    assert resp.status_code == 200
    d = resp.json()

    assert d["champion"]["id"] == cid
    slot_indices = {s["slot_index"] for s in d["item_slots"]}
    assert {0, 1, 2}.issubset(slot_indices)
    for slot in d["item_slots"]:
        assert slot["slot_label"] == SLOT_LABELS[slot["slot_index"]]
        assert slot["items"]
        for item in slot["items"]:
            assert {"item_id", "wpa", "initial_wp", "win_rate", "games"}.issubset(item.keys())
            assert "avg_time" not in item

    assert {"counter_risk_pct", "true_spread_pct"}.issubset(d["champion"].keys())
    assert set(d["champion"]["role_spreads"].keys()) == set(ALL_ROLES)
    assert len(d["offlane_counters"]) == len(ALL_ROLES) - 1

    role_dist = d["role_distribution"]
    assert role_dist
    for rr in role_dist:
        assert {"role", "games", "pick_share", "win_rate"}.issubset(rr.keys())
        assert rr["games"] > 0
        assert 0.0 <= rr["pick_share"] <= 100.0
        assert 0.0 <= rr["win_rate"] <= 100.0
    assert 99.0 <= sum(rr["pick_share"] for rr in role_dist) <= 101.0

    assert len(d["scaling"]["points"]) >= 3
    assert "power_per_min" in d["scaling"]["points"][0]
    assert d["mastery"]["buckets"]

    valid_statuses = {"strong", "weak", "neutral", "low_sample"}
    runes = d["runes"]
    expected_trees = {int(t["id"]): t for t in ddragon.rune_trees}
    assert len(runes["primary_trees"]) == len(expected_trees)
    assert len(runes["secondary_trees_grid"]) == len(expected_trees)
    assert len(runes["stat_shard_grid"]) == len(STAT_SHARD_GRID)
    for tree in runes["primary_trees"]:
        ref_tree = expected_trees[int(tree["id"])]
        assert tree["status"] in valid_statuses
        assert [len(s) for s in tree["slots"]] == [len(s) for s in ref_tree["slots"]]
        assert tree["slots"][0]
        for slot in tree["slots"]:
            assert all(node["status"] in valid_statuses for node in slot)
    for tree in runes["secondary_trees_grid"]:
        ref_tree = expected_trees[int(tree["id"])]
        assert tree["status"] in valid_statuses
        assert [len(s) for s in tree["slots"]] == [len(s) for s in ref_tree["slots"][1:4]]
        for slot in tree["slots"]:
            assert all(node["status"] in valid_statuses for node in slot)
    for row, expected_row in zip(runes["stat_shard_grid"], STAT_SHARD_GRID, strict=True):
        assert len(row["items"]) == len(expected_row["items"])
        assert all(shard["status"] in valid_statuses for shard in row["items"])


def test_champion_detail_context_accepts_valid_and_normalizes_unknown(
    authed_client: TestClient,
    sample_champion: dict[str, object],
) -> None:
    cid = sample_champion["champion_id"]
    r_all = authed_client.get(f"/api/v1/champions/{cid}?role=PRIMARY&context=all")
    r_ahead = authed_client.get(f"/api/v1/champions/{cid}?role=PRIMARY&context=ahead")
    assert r_all.status_code == 200
    assert r_ahead.status_code == 200
    assert r_ahead.json()["context"] == "ahead"
    all_totals = {s["slot_index"]: s["total_games"] for s in r_all.json()["item_slots"]}
    ahead_slots = r_ahead.json()["item_slots"]
    assert ahead_slots
    assert any(s["total_games"] < all_totals[s["slot_index"]] for s in ahead_slots if s["slot_index"] in all_totals)

    r_unknown = authed_client.get(f"/api/v1/champions/{cid}?role=PRIMARY&context=vs_tank")
    assert r_unknown.status_code == 200
    assert r_unknown.json()["context"] == "all"


def test_conditional_item_wpa_filters_matches_ignores_malformed_tokens_and_keeps_slot_switchable(
    authed_client: TestClient,
    sample_champion: dict[str, object],
) -> None:
    cid = sample_champion["champion_id"]
    r_base = authed_client.get(f"/api/v1/champions/{cid}/items?role=PRIMARY&context=all")
    assert r_base.status_code == 200
    base = r_base.json()
    assert base["champion_id"] == cid
    assert base["conditioned_matches"] > 0

    slot2 = next((s for s in base["item_slots"] if s["slot_index"] == 2), None)
    assert slot2 is not None and slot2["items"]
    first_item_id = slot2["items"][0]["item_id"]

    # Exercises valid slot:item, malformed tokens, non-numeric IDs, and out-of-range slot index (99)
    r_cond = authed_client.get(
        f"/api/v1/champions/{cid}/items?role=PRIMARY&context=all&selected=2:{first_item_id},bad,99:abc,99:1055"
    )
    assert r_cond.status_code == 200
    cond = r_cond.json()
    assert cond["selected"] == {"2": first_item_id}
    assert 0 < cond["conditioned_matches"] < base["conditioned_matches"]
    # Slot 2 itself remains unconditioned and switchable (prevents immortal-time bias)
    cond_slot2 = next((s for s in cond["item_slots"] if s["slot_index"] == 2), None)
    assert cond_slot2 is not None
    assert cond_slot2["total_games"] == slot2["total_games"]
    assert {i["item_id"] for i in slot2["items"]}.issubset({i["item_id"] for i in cond_slot2["items"]})


def test_matchup_deep_dive_returns_summary_and_respects_role_filters(
    authed_client: TestClient,
    sample_champion: dict[str, object],
) -> None:
    cid_a = sample_champion["champion_id"]
    role_a = str(sample_champion["role"])
    detail = authed_client.get(f"/api/v1/champions/{cid_a}?role={role_a}").json()
    lane_opponents = detail["counters_strong"] + detail["counters_weak"]
    assert lane_opponents
    cid_b = lane_opponents[0]["champion_id"]

    r_all = authed_client.get(f"/api/v1/matchups/{cid_a}/{cid_b}")
    assert r_all.status_code == 200
    d_all = r_all.json()
    assert d_all["champ_a"]["id"] == cid_a
    assert d_all["champ_b"]["id"] == cid_b
    assert {"games", "win_rate", "expected_wr", "shrunk_delta"}.issubset(d_all["summary"].keys())
    assert d_all["summary"]["games"] > 0
    assert "points" in d_all["scaling_a"]
    assert "points" in d_all["scaling_b"]

    r_same_lane = authed_client.get(f"/api/v1/matchups/{cid_a}/{cid_b}?role_a={role_a}&role_b={role_a}")
    assert r_same_lane.status_code == 200
    assert 0 < r_same_lane.json()["summary"]["games"] <= d_all["summary"]["games"]

    r_unplayed = authed_client.get(f"/api/v1/matchups/{cid_a}/{cid_b}?role_a=INVALID&role_b=INVALID")
    assert r_unplayed.status_code == 200
    assert r_unplayed.json()["summary"]["games"] == 0


def test_spectral_endpoint_returns_nodes_and_non_empty_clusters(authed_client: TestClient) -> None:
    resp = authed_client.get("/api/v1/spectral")
    assert resp.status_code == 200
    spec = resp.json()
    assert spec["nodes"]
    assert len(spec["clusters"]) >= 2
    assert all(cl["name"] and cl["champions"] for cl in spec["clusters"])


def test_draft_recommend_excludes_picked_champions_and_respects_target_role(authed_client: TestClient) -> None:
    baseline = authed_client.post(
        "/api/v1/draft/recommend",
        json={"allies": [], "enemies": [], "target_role": "TOP"},
    )
    assert baseline.status_code == 200
    base_recs = baseline.json()["recommendations"]
    assert len(base_recs) >= 2
    assert all(r["role"] == "TOP" for r in base_recs)

    ally_id, enemy_id = base_recs[0]["champion_id"], base_recs[1]["champion_id"]
    resp = authed_client.post(
        "/api/v1/draft/recommend",
        json={"allies": [ally_id], "enemies": [enemy_id], "target_role": "TOP"},
    )
    assert resp.status_code == 200
    recs = resp.json()["recommendations"]
    assert recs
    assert all(r["champion_id"] not in (ally_id, enemy_id) for r in recs)
    assert all(r["role"] == "TOP" for r in recs)


# ---------------------------------------------------------------------------
# Analytics & Mathematical Invariants
# ---------------------------------------------------------------------------


def test_draft_blind_safety_tracks_unrevealed_enemy_roles() -> None:
    nodes = [
        _make_spectral_node(1, "TOP"),
        _make_spectral_node(2, "JUNGLE"),
        _make_spectral_node(3, "BOT"),
        _make_spectral_node(101, "TOP", blindable=None),
        _make_spectral_node(102, "JUNGLE", blindable=None),
        _make_spectral_node(103, "MID", blindable=None),
        _make_spectral_node(104, "BOT", blindable=None),
        _make_spectral_node(105, "SUPPORT", blindable=None),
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
    assert full_enemy
    assert all(v == 0.0 for v in full_enemy.values())


def test_draft_recommender_isolates_flex_champion_spread_by_target_role() -> None:
    nodes = [
        _make_spectral_node(10, "BOT", roles=["BOT", "SUPPORT"]),
        _make_spectral_node(11, "SUPPORT", roles=["SUPPORT"]),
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
    assert recs[11] > recs[10]


def test_draft_recommender_scopes_synergy_to_candidate_and_ally_roles() -> None:
    nodes = [
        _make_spectral_node(1, "MID", roles=["MID", "SUPPORT"]),
        _make_spectral_node(2, "BOT", roles=["BOT"]),
    ]
    syn_df = pd.DataFrame([
        {"champ_a": 1, "role_a": "MID", "champ_b": 2, "role_b": "BOT", "games": 200, "wins": 120, "expected_wr": 0.5, "raw_delta": 0.1, "shrunk_delta": 0.03},
        {"champ_a": 1, "role_a": "SUPPORT", "champ_b": 2, "role_b": "BOT", "games": 200, "wins": 96, "expected_wr": 0.5, "raw_delta": -0.02, "shrunk_delta": -0.005},
    ])
    sup_recs = recommend_draft_picks([2], [], "SUPPORT", {"nodes": nodes}, syn_df, pd.DataFrame(), ally_roles={2: "BOT"})
    assert len(sup_recs) == 1
    assert sup_recs[0]["synergy_score"] < 0.0


def test_role_spread_matrix_is_symmetric_and_bounded_under_noise() -> None:
    rng = np.random.default_rng(7)
    rows = [
        {
            "champ_a": ca,
            "role_a": ra,
            "champ_b": cb,
            "role_b": rb,
            "games": 30,
            "expected_wr": 0.5,
            "raw_delta": float(rng.normal(0.0, 0.08)),
        }
        for ra in ALL_ROLES
        for rb in ALL_ROLES
        for ca in range(1, 6)
        for cb in range(10, 22)
    ]
    mat = compute_role_spread_matrix(pd.DataFrame(rows))
    assert len(mat) == len(ALL_ROLES) ** 2
    assert all(v > 0.002 for v in mat.values())
    for (ra, rb), val in mat.items():
        assert abs(val - mat[(rb, ra)]) < 1e-12


def test_regularized_pairs_adjusts_noise_variance_for_degrees_of_freedom() -> None:
    parts_df = pd.DataFrame([
        {"champion_id": 1, "role": "TOP", "games": 200, "wins": 100},
        {"champion_id": 2, "role": "TOP", "games": 200, "wins": 100},
    ])
    pair_df = pd.DataFrame([
        {"champ_a": 1, "role_a": "TOP", "champ_b": 2, "role_b": "TOP", "relation": "counter", "games": 50, "wins": 25},
        {"champ_a": 2, "role_a": "TOP", "champ_b": 1, "role_b": "TOP", "relation": "counter", "games": 50, "wins": 25},
    ])
    out = compute_regularized_pairs(pair_df, parts_df, "counter", min_games=5)
    assert len(out) == 2
    naive = 0.25 / 50.0
    assert all(float(v) < naive * 0.75 for v in out["noise_var"])


def test_blindability_keeps_prior_only_at_baseline_and_penalizes_high_spread() -> None:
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
    assert bd[1]["by_role"]["TOP"]["blindability"] == bd[1]["blindability"]


def test_team_fit_keeps_prior_only_at_baseline_and_penalizes_high_spread() -> None:
    flat_mat = {(ra, rb): 0.008 for ra in ALL_ROLES for rb in ALL_ROLES}
    rows_syn = [
        {"champ_a": 1, "role_a": "BOT", "champ_b": cb, "role_b": "SUPPORT", "games": 120, "wins": 60, "expected_wr": 0.5, "raw_delta": 0.0, "shrunk_delta": 0.0}
        for cb in range(20, 22)
    ] + [
        {"champ_a": 2, "role_a": "BOT", "champ_b": cb, "role_b": "SUPPORT", "games": 200, "wins": 100 + (18 if cb % 2 == 0 else -18), "expected_wr": 0.5, "raw_delta": 0.09 if cb % 2 == 0 else -0.09, "shrunk_delta": 0.0}
        for cb in range(20, 28)
    ] + [
        {"champ_a": 2, "role_a": "MID", "champ_b": cb, "role_b": "JUNGLE", "games": 120, "wins": 60, "expected_wr": 0.5, "raw_delta": 0.0, "shrunk_delta": 0.0}
        for cb in range(30, 32)
    ]
    details = compute_synergy_team_fit_details(pd.DataFrame(rows_syn), synergy_role_matrix=flat_mat)
    assert 45.0 <= details[1]["centrality"] <= 55.0
    assert details[2]["centrality"] < details[1]["centrality"] - 20.0
    assert details[2]["by_role"]["MID"] > details[2]["by_role"]["BOT"] + 20.0


def test_format_champion_pairs_scopes_lane_counters_and_excludes_same_role_synergies() -> None:
    ctr_df = pd.DataFrame([
        {"champ_a": 14, "role_a": "TOP", "champ_b": 17, "role_b": "TOP", "games": 500, "wins": 300, "expected_wr": 0.5, "raw_delta": 0.10, "shrunk_delta": 0.04},
        {"champ_a": 14, "role_a": "JUNGLE", "champ_b": 64, "role_b": "JUNGLE", "games": 400, "wins": 220, "expected_wr": 0.5, "raw_delta": 0.05, "shrunk_delta": 0.015},
    ])
    syn_df = pd.DataFrame([
        {"champ_a": 14, "role_a": "TOP", "champ_b": 876, "role_b": "JUNGLE", "games": 420, "wins": 260, "expected_wr": 0.5, "raw_delta": 0.12, "shrunk_delta": 0.03},
        {"champ_a": 14, "role_a": "JUNGLE", "champ_b": 234, "role_b": "JUNGLE", "games": 10, "wins": 8, "expected_wr": 0.5, "raw_delta": 0.30, "shrunk_delta": 0.02},
        {"champ_a": 14, "role_a": "JUNGLE", "champ_b": 61, "role_b": "MID", "games": 300, "wins": 170, "expected_wr": 0.5, "raw_delta": 0.067, "shrunk_delta": 0.01},
        {"champ_a": 14, "role_a": "JUNGLE", "champ_b": 81, "role_b": "BOT", "games": 300, "wins": 130, "expected_wr": 0.5, "raw_delta": -0.067, "shrunk_delta": -0.012},
        {"champ_a": 14, "role_a": "TOP", "champ_b": 121, "role_b": "JUNGLE", "games": 300, "wins": 110, "expected_wr": 0.5, "raw_delta": -0.133, "shrunk_delta": -0.03},
    ])
    jg_strong, _ = format_champion_pairs(ctr_df, 14, limit=8, same_role_only=True, my_role="JUNGLE")
    assert [r["champion_id"] for r in jg_strong] == [64]
    assert jg_strong[0]["role"] == "JUNGLE"

    jg_syn, jg_anti = format_champion_pairs(syn_df, 14, limit=8, same_role_only=False, my_role="JUNGLE")
    assert [r["champion_id"] for r in jg_syn] == [61]
    assert jg_syn[0]["role"] == "MID"
    assert [r["champion_id"] for r in jg_anti] == [81]
    assert jg_anti[0]["role"] == "BOT"


def test_spectral_topology_gates_flex_roles_by_games_share_and_win_rate() -> None:
    parts_df = pd.DataFrame([
        {"champion_id": 54, "role": "TOP", "games": 1000, "wins": 510},
        {"champion_id": 54, "role": "SUPPORT", "games": 250, "wins": 115},  # 46% WR (< 51 - 1.5) -> rejected
        {"champion_id": 54, "role": "MID", "games": 250, "wins": 128},      # 51.2% WR & >=15% & >=200 -> accepted
        {"champion_id": 54, "role": "JUNGLE", "games": 80, "wins": 42},     # < 200 games -> rejected
        {"champion_id": 10, "role": "JUNGLE", "games": 600, "wins": 300},
        {"champion_id": 11, "role": "BOT", "games": 600, "wins": 300},
        {"champion_id": 12, "role": "SUPPORT", "games": 600, "wins": 300},
    ])
    syn_df = pd.DataFrame([
        {"champ_a": a, "role_a": ra, "champ_b": b, "role_b": rb, "games": 100, "wins": 55, "expected_wr": 0.5, "raw_delta": 0.05, "shrunk_delta": 0.01}
        for a, ra in [(54, "TOP"), (10, "JUNGLE"), (11, "BOT"), (12, "SUPPORT")]
        for b, rb in [(54, "TOP"), (10, "JUNGLE"), (11, "BOT"), (12, "SUPPORT")]
        if a != b
    ])
    topo = compute_spectral_topology(syn_df, pd.DataFrame(), parts_df)
    node_54 = next((n for n in topo["nodes"] if n["champion_id"] == 54), None)
    assert node_54 is not None
    assert set(node_54["roles"]) == {"TOP", "MID"}


def test_scaling_curve_ignores_noisy_late_level_bounce() -> None:
    min_df = pd.DataFrame([
        {"minute": m, "games": 500, "val_mean": v}
        for m, v in [(4, 0.004), (10, 0.003), (16, 0.0), (22, -0.002), (28, -0.004)]
    ])
    lvl_df = pd.DataFrame([
        {"lvl": 1, "games": 500, "val_mean": 0.004},
        {"lvl": 4, "games": 500, "val_mean": 0.0035},
        {"lvl": 8, "games": 500, "val_mean": 0.0},
        {"lvl": 12, "games": 500, "val_mean": -0.0015},
        {"lvl": 16, "games": 500, "val_mean": -0.0035},
        {"lvl": 18, "games": 20, "val_mean": 0.006},
    ])
    curve = compute_scaling_curve_from_aggs(min_df, lvl_df)
    assert curve["archetype"] == "Falling"
    assert curve["slope"] < 0.0
    assert classify_curve_shape(curve["level_points"]) == "Falling"


def test_compute_scaling_curve_from_raw_rows_matches_shape() -> None:
    rows = [
        {"minute": m, "delta_wp_per_min": v, "champ_level": lv}
        for m, lv, v in [(4, 3, -0.004), (10, 7, -0.002), (16, 11, 0.001), (22, 14, 0.003), (28, 17, 0.005)]
        for _ in range(40)
    ]
    sc = compute_scaling_curve(pd.DataFrame(rows))
    assert sc["archetype"] == "Rising"
    assert sc["slope"] > 0.0
    assert len(sc["points"]) == 5


def test_wpa_oof_slot_centering_zeros_per_slot_mean() -> None:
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
    assert {2, 3}.issubset(slot_means.keys())
    scored = score_item_wpa_oof(df.copy(), models, slot_means=slot_means)
    assert abs(float(scored.loc[scored["slot_index"] == 2, "wpa"].mean())) < 1e-3
    assert abs(float(scored.loc[scored["slot_index"] == 3, "wpa"].mean())) < 1e-3


def test_summary_aggregators_match_raw_functions(sample_champion: dict[str, object]) -> None:
    repo = get_repository()
    f = QueryFilters()
    cid = int(str(sample_champion["champion_id"]))

    # 1. Item slots summary & unconditioned parity vs raw item events (all & ahead)
    raw_items = repo.fetch_item_events(f, champion_id=cid)
    sum_items = repo.fetch_item_slot_summary(f, champion_id=cid)
    slots_raw = aggregate_item_slots(raw_items, min_games=10)
    slots_sum = aggregate_item_slots_from_summary(sum_items, context="all", min_games=10)
    cond_slots, cond_count = aggregate_item_slots_conditioned(raw_items, selected=None, min_games=10)
    assert slots_raw
    assert cond_slots == slots_raw
    assert cond_count == int(raw_items["match_id"].nunique())
    assert [s["slot_index"] for s in slots_raw] == [s["slot_index"] for s in slots_sum]
    for sr, ss in zip(slots_raw, slots_sum, strict=True):
        assert sr["total_games"] == ss["total_games"]
        assert sr["items"]
        assert [i["item_id"] for i in sr["items"]] == [i["item_id"] for i in ss["items"]]
        for ir, isum in zip(sr["items"], ss["items"], strict=True):
            assert ir["games"] == isum["games"]
            assert abs(ir["wpa"] - isum["wpa"]) <= 0.02
            assert abs(ir["initial_wp"] - isum["initial_wp"]) <= 0.02
            assert abs(ir["win_rate"] - isum["win_rate"]) <= 0.02

    ahead_raw = aggregate_item_slots(raw_items[raw_items["game_state_context"] == "ahead"], min_games=10)
    ahead_sum = aggregate_item_slots_from_summary(sum_items, context="ahead", min_games=10)
    assert ahead_raw
    assert [s["slot_index"] for s in ahead_raw] == [s["slot_index"] for s in ahead_sum]

    # 2. Rune summary vs raw participants
    raw_parts = repo.fetch_participants(f, champion_id=cid)
    sum_runes = repo.fetch_rune_summary(f, champion_id=cid)
    runes_raw = aggregate_rune_wpa(raw_parts)
    total_g = len(raw_parts)
    base_wr = float(raw_parts["win"].astype(float).mean())
    runes_sum = aggregate_rune_wpa_from_summary(sum_runes, total_g, base_wr)
    assert runes_raw["keystones"]
    assert runes_raw["keystones"] == runes_sum["keystones"]
    assert runes_raw["primary_trees"] == runes_sum["primary_trees"]
    assert runes_raw["secondary_trees_grid"] == runes_sum["secondary_trees_grid"]
    assert runes_raw["stat_shard_grid"] == runes_sum["stat_shard_grid"]

    # 3. Mastery summary vs raw participants
    mc_raw = compute_mastery_curve(raw_parts)
    mc_sum = compute_mastery_curve_from_summary(repo.fetch_mastery_summary(f), cid)
    assert mc_raw["buckets"]
    assert mc_raw == mc_sum


# ---------------------------------------------------------------------------
# Storage, Caching & Rate-Limiting Boundaries
# ---------------------------------------------------------------------------


def test_expand_tiers_uses_authoritative_groups_and_handles_edge_cases() -> None:
    assert expand_tiers(None) is None
    assert expand_tiers("") is None
    assert expand_tiers("ALL") is None
    assert expand_tiers("all") is None
    assert expand_tiers("NOT_A_TIER") is None

    for group_name, expected in TIER_GROUPS.items():
        assert expand_tiers(group_name) == expected
        assert expand_tiers(group_name.lower()) == expected

    for tier in TIER_ORDER:
        assert expand_tiers(tier) == [tier]
        assert expand_tiers(tier.lower()) == [tier]


def test_replace_partition_rejects_disallowed_tables_and_invalid_dates() -> None:
    repo = BigQueryRepository.__new__(BigQueryRepository)
    with pytest.raises(ValueError):
        repo.replace_partition("participants", "2026-12-31", pd.DataFrame())
    with pytest.raises(ValueError):
        repo.replace_partition("item_events_scored", "2026/12/31", pd.DataFrame())
    with pytest.raises(ValueError):
        repo.replace_partition("item_events_scored", "2026-12-31; DROP TABLE", pd.DataFrame())


def test_mastery_cache_persists_compressed_reads_legacy_json_and_expires_ttl(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [1_700_000_000.0]
    monkeypatch.setattr(riot_client_mod.time, "time", lambda: now[0])

    db_path = tmp_path / "mastery_cache.sqlite"
    cache = MasteryCache(db_path, ttl_sec=10, max_mem_entries=2)
    assert cache.get("p1") is None
    cache.put("p1", {107: 42_000, 266: 12_300})
    cache.put("p2", {81: 5_000})
    cache.put("p3", {222: 9_000})  # evicts p1 from RAM, still persisted in SQLite
    cache.close()

    # Inspect persisted SQLite boundary directly & seed a legacy uncompressed JSON row
    with sqlite3.connect(db_path) as conn:
        raw_row = conn.execute("SELECT payload FROM player_mastery WHERE puuid = 'p1'").fetchone()
        assert raw_row is not None and isinstance(raw_row[0], bytes)
        conn.execute(
            "INSERT OR REPLACE INTO player_mastery (puuid, fetched_at, payload) VALUES (?, ?, ?)",
            ("legacy_p", int(now[0]), '{"107": 77777}'),
        )
        conn.commit()

    reloaded = MasteryCache(db_path, ttl_sec=10, max_mem_entries=2)
    p1 = reloaded.get("p1")
    assert p1 is not None
    assert p1[107] == 42_000
    assert p1.get(999, 0) == 0
    assert reloaded.get("legacy_p") == {107: 77_777}

    # Advance deterministic clock past TTL and verify expiry + pruning removes SQLite rows
    now[0] += 25.0
    assert reloaded.get("p2") is None
    assert reloaded.prune_expired() >= 1
    reloaded.close()
    with sqlite3.connect(db_path) as conn:
        remaining = conn.execute("SELECT COUNT(*) FROM player_mastery").fetchone()
        assert remaining is not None and remaining[0] == 0


def test_token_bucket_shared_backoff_delays_acquire(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [100.0]
    slept: list[float] = []

    monkeypatch.setattr(riot_client_mod.time, "monotonic", lambda: clock[0])

    async def _fake_sleep(delay: float) -> None:
        slept.append(delay)
        clock[0] += delay

    monkeypatch.setattr(riot_client_mod.asyncio, "sleep", _fake_sleep)

    async def _run() -> None:
        bucket = TokenBucket(rate_per_sec=100.0, capacity=10.0)
        await bucket.backoff(2.5)
        await bucket.acquire()

    asyncio.run(_run())
    assert slept
    assert sum(slept) >= 2.5


def test_gcs_swr_serves_stale_snapshot_immediately_and_refreshes_once(monkeypatch: pytest.MonkeyPatch) -> None:
    local_cache: cache_mod.TTLCache[dict[str, object]] = cache_mod.TTLCache(max_size=4, ttl_seconds=60.0)
    stale_payload = {"champions": [{"champion_id": 1}], "total_matches_sampled": 10}
    fresh_payload = {"champions": [{"champion_id": 1}, {"champion_id": 2}], "total_matches_sampled": 20}
    allow_compute = threading.Event()
    refresh_done = threading.Event()
    compute_calls = 0
    written: list[tuple[str, dict[str, object]]] = []

    monkeypatch.setattr(cache_mod, "read_gcs_snapshot", lambda _name: (stale_payload, 7200.0))

    def _fake_write(name: str, payload: dict[str, object]) -> None:
        written.append((name, payload))
        refresh_done.set()

    monkeypatch.setattr(cache_mod, "_write_gcs_snapshot", _fake_write)

    def _gated_compute() -> dict[str, object]:
        nonlocal compute_calls
        assert allow_compute.wait(timeout=2.0)
        compute_calls += 1
        return fresh_payload

    # Returns stale snapshot BEFORE background compute is even allowed to proceed
    res1 = cache_mod.get_with_gcs_swr(local_cache, "k", "meta_test.json", stale_after_sec=1200.0, compute=_gated_compute)
    assert res1 == stale_payload
    assert compute_calls == 0

    # A second cold miss while refresh is in-flight must NOT spawn a duplicate background refresh
    second_cache: cache_mod.TTLCache[dict[str, object]] = cache_mod.TTLCache(max_size=4, ttl_seconds=60.0)
    res2 = cache_mod.get_with_gcs_swr(second_cache, "k", "meta_test.json", stale_after_sec=1200.0, compute=_gated_compute)
    assert res2 == stale_payload

    allow_compute.set()
    assert refresh_done.wait(timeout=2.0)
    assert compute_calls == 1
    assert local_cache.get("k") == fresh_payload
    assert written == [("meta_test.json", fresh_payload)]


def test_read_gcs_snapshot_rejects_mismatched_version_and_accepts_current(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json

    class _FakeBlob:
        def __init__(self, payload: str) -> None:
            self._payload = payload

        def download_as_text(self) -> str:
            return self._payload

    class _FakeBucket:
        def __init__(self, blobs: dict[str, str]) -> None:
            self._blobs = blobs

        def blob(self, path: str) -> _FakeBlob:
            return _FakeBlob(self._blobs[path])

    now = 1_700_000_000.0
    monkeypatch.setattr(cache_mod.time, "time", lambda: now)
    fake_bucket = _FakeBucket({
        "cache/legacy.json": json.dumps({"ts": now - 10.0, "data": {"ok": True}}),
        "cache/old_v.json": json.dumps({"v": cache_mod.GCS_SNAPSHOT_VERSION - 1, "ts": now - 10.0, "data": {"ok": True}}),
        "cache/current.json": json.dumps({"v": cache_mod.GCS_SNAPSHOT_VERSION, "ts": now - 15.0, "data": {"ok": True}}),
    })
    monkeypatch.setattr(cache_mod, "_get_gcs_bucket", lambda: fake_bucket)

    assert cache_mod.read_gcs_snapshot("legacy.json")[0] is None
    assert cache_mod.read_gcs_snapshot("old_v.json")[0] is None
    payload, age = cache_mod.read_gcs_snapshot("current.json")
    assert payload == {"ok": True}
    assert age == pytest.approx(15.0)
