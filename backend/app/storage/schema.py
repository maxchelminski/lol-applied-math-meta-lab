"""Table schemas shared between local DuckDB and production BigQuery."""

from __future__ import annotations

DUCKDB_DDL = [
    """
    CREATE TABLE IF NOT EXISTS matches (
        match_id VARCHAR PRIMARY KEY,
        match_date DATE NOT NULL,
        patch VARCHAR NOT NULL,
        region VARCHAR NOT NULL,
        avg_tier VARCHAR NOT NULL,
        avg_rank_num DOUBLE NOT NULL,
        duration_sec INTEGER NOT NULL,
        winning_team INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS participants (
        match_id VARCHAR NOT NULL,
        match_date DATE NOT NULL,
        region VARCHAR NOT NULL,
        avg_tier VARCHAR NOT NULL,
        team_id INTEGER NOT NULL,
        puuid VARCHAR NOT NULL,
        champion_id INTEGER NOT NULL,
        champion_name VARCHAR NOT NULL,
        role VARCHAR NOT NULL,
        win BOOLEAN NOT NULL,
        kills INTEGER NOT NULL,
        deaths INTEGER NOT NULL,
        assists INTEGER NOT NULL,
        gold_earned INTEGER NOT NULL,
        cs INTEGER NOT NULL,
        keystone_id INTEGER NOT NULL,
        secondary_tree_id INTEGER NOT NULL,
        primary_rune_1 INTEGER DEFAULT 0,
        primary_rune_2 INTEGER DEFAULT 0,
        primary_rune_3 INTEGER DEFAULT 0,
        secondary_rune_1 INTEGER DEFAULT 0,
        secondary_rune_2 INTEGER DEFAULT 0,
        stat_offense INTEGER DEFAULT 0,
        stat_flex INTEGER DEFAULT 0,
        stat_defense INTEGER DEFAULT 0,
        mastery_points INTEGER NOT NULL,
        champ_games_played INTEGER NOT NULL,
        enemy_armor_heavy BOOLEAN NOT NULL,
        enemy_ap_heavy BOOLEAN NOT NULL,
        enemy_healing_heavy BOOLEAN NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS item_events_scored (
        match_id VARCHAR NOT NULL,
        match_date DATE NOT NULL,
        region VARCHAR NOT NULL,
        avg_tier VARCHAR NOT NULL,
        champion_id INTEGER NOT NULL,
        role VARCHAR NOT NULL,
        item_id INTEGER NOT NULL,
        slot_index INTEGER NOT NULL,
        timestamp_min DOUBLE NOT NULL,
        game_state_context VARCHAR NOT NULL,
        enemy_armor_heavy BOOLEAN NOT NULL,
        enemy_ap_heavy BOOLEAN NOT NULL,
        enemy_healing_heavy BOOLEAN NOT NULL,
        gold_diff DOUBLE NOT NULL,
        xp_diff DOUBLE NOT NULL,
        obj_diff DOUBLE NOT NULL,
        turret_diff DOUBLE DEFAULT 0.0,
        dragon_diff DOUBLE DEFAULT 0.0,
        baron_diff DOUBLE DEFAULT 0.0,
        grub_diff DOUBLE DEFAULT 0.0,
        player_gold_diff DOUBLE DEFAULT 0.0,
        player_xp_diff DOUBLE DEFAULT 0.0,
        avg_rank_num DOUBLE NOT NULL,
        wp_before DOUBLE NOT NULL,
        wp_after DOUBLE NOT NULL,
        wpa DOUBLE NOT NULL,
        win BOOLEAN NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS scaling_minute_scored (
        match_id VARCHAR NOT NULL,
        match_date DATE NOT NULL,
        region VARCHAR NOT NULL,
        avg_tier VARCHAR NOT NULL,
        champion_id INTEGER NOT NULL,
        role VARCHAR NOT NULL,
        minute INTEGER NOT NULL,
        champ_level INTEGER DEFAULT 1,
        level_diff DOUBLE DEFAULT 0.0,
        gold_diff DOUBLE NOT NULL,
        xp_diff DOUBLE NOT NULL,
        turret_diff DOUBLE DEFAULT 0.0,
        dragon_diff DOUBLE DEFAULT 0.0,
        baron_diff DOUBLE DEFAULT 0.0,
        grub_diff DOUBLE DEFAULT 0.0,
        avg_rank_num DOUBLE NOT NULL,
        wp_t DOUBLE NOT NULL,
        wp_t_plus_1 DOUBLE NOT NULL,
        delta_wp_per_min DOUBLE NOT NULL,
        expected_wp DOUBLE NOT NULL,
        actual_win DOUBLE NOT NULL,
        causal_power_residual DOUBLE NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pair_stats_daily (
        match_date DATE NOT NULL,
        region VARCHAR NOT NULL,
        avg_tier VARCHAR NOT NULL,
        champ_a INTEGER NOT NULL,
        role_a VARCHAR NOT NULL,
        champ_b INTEGER NOT NULL,
        role_b VARCHAR NOT NULL,
        relation VARCHAR NOT NULL,
        games INTEGER NOT NULL,
        wins INTEGER NOT NULL,
        elo_sum DOUBLE NOT NULL
    )
    """,
]

TABLE_NAMES = [
    "matches",
    "participants",
    "item_events_scored",
    "scaling_minute_scored",
    "pair_stats_daily",
]
