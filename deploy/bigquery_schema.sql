-- BigQuery schema for League Meta Lab (partitioned by match_date, clustered for low scan cost)
-- Free tier includes 10 GB storage + 1 TB queries/month.

CREATE SCHEMA IF NOT EXISTS `league_meta_lab`
OPTIONS(location="us-central1");

CREATE TABLE IF NOT EXISTS `league_meta_lab.matches` (
  match_id STRING NOT NULL,
  match_date DATE NOT NULL,
  patch STRING NOT NULL,
  region STRING NOT NULL,
  avg_tier STRING NOT NULL,
  avg_rank_num FLOAT64 NOT NULL,
  duration_sec INT64 NOT NULL,
  winning_team INT64 NOT NULL
)
PARTITION BY match_date
CLUSTER BY region, avg_tier;

CREATE TABLE IF NOT EXISTS `league_meta_lab.participants` (
  match_id STRING NOT NULL,
  match_date DATE NOT NULL,
  region STRING NOT NULL,
  avg_tier STRING NOT NULL,
  team_id INT64 NOT NULL,
  puuid STRING NOT NULL,
  champion_id INT64 NOT NULL,
  champion_name STRING NOT NULL,
  role STRING NOT NULL,
  win BOOL NOT NULL,
  kills INT64 NOT NULL,
  deaths INT64 NOT NULL,
  assists INT64 NOT NULL,
  gold_earned INT64 NOT NULL,
  cs INT64 NOT NULL,
  keystone_id INT64 NOT NULL,
  secondary_tree_id INT64 NOT NULL,
  primary_rune_1 INT64,
  primary_rune_2 INT64,
  primary_rune_3 INT64,
  secondary_rune_1 INT64,
  secondary_rune_2 INT64,
  stat_offense INT64,
  stat_flex INT64,
  stat_defense INT64,
  mastery_points INT64 NOT NULL,
  champ_games_played INT64 NOT NULL,
  enemy_armor_heavy BOOL NOT NULL,
  enemy_ap_heavy BOOL NOT NULL,
  enemy_healing_heavy BOOL NOT NULL
)
PARTITION BY match_date
CLUSTER BY champion_id, role, avg_tier;

CREATE TABLE IF NOT EXISTS `league_meta_lab.item_events_scored` (
  match_id STRING NOT NULL,
  match_date DATE NOT NULL,
  region STRING NOT NULL,
  avg_tier STRING NOT NULL,
  champion_id INT64 NOT NULL,
  role STRING NOT NULL,
  item_id INT64 NOT NULL,
  slot_index INT64 NOT NULL,
  timestamp_min FLOAT64 NOT NULL,
  game_state_context STRING NOT NULL,
  enemy_armor_heavy BOOL NOT NULL,
  enemy_ap_heavy BOOL NOT NULL,
  enemy_healing_heavy BOOL NOT NULL,
  gold_diff FLOAT64 NOT NULL,
  xp_diff FLOAT64 NOT NULL,
  obj_diff FLOAT64 NOT NULL,
  turret_diff FLOAT64,
  dragon_diff FLOAT64,
  baron_diff FLOAT64,
  grub_diff FLOAT64,
  player_gold_diff FLOAT64,
  player_xp_diff FLOAT64,
  avg_rank_num FLOAT64 NOT NULL,
  wp_before FLOAT64 NOT NULL,
  wp_after FLOAT64 NOT NULL,
  wpa FLOAT64 NOT NULL,
  win BOOL NOT NULL
)
PARTITION BY match_date
CLUSTER BY champion_id, slot_index, game_state_context;

CREATE TABLE IF NOT EXISTS `league_meta_lab.scaling_minute_scored` (
  match_id STRING NOT NULL,
  match_date DATE NOT NULL,
  region STRING NOT NULL,
  avg_tier STRING NOT NULL,
  champion_id INT64 NOT NULL,
  role STRING NOT NULL,
  minute INT64 NOT NULL,
  champ_level INT64,
  level_diff FLOAT64,
  gold_diff FLOAT64 NOT NULL,
  xp_diff FLOAT64 NOT NULL,
  turret_diff FLOAT64,
  dragon_diff FLOAT64,
  baron_diff FLOAT64,
  grub_diff FLOAT64,
  avg_rank_num FLOAT64 NOT NULL,
  wp_t FLOAT64 NOT NULL,
  wp_t_plus_1 FLOAT64 NOT NULL,
  delta_wp_per_min FLOAT64 NOT NULL,
  expected_wp FLOAT64 NOT NULL,
  actual_win FLOAT64 NOT NULL,
  causal_power_residual FLOAT64 NOT NULL
)
PARTITION BY match_date
CLUSTER BY champion_id, role, minute;

CREATE TABLE IF NOT EXISTS `league_meta_lab.pair_stats_daily` (
  match_date DATE NOT NULL,
  region STRING NOT NULL,
  avg_tier STRING NOT NULL,
  champ_a INT64 NOT NULL,
  role_a STRING NOT NULL,
  champ_b INT64 NOT NULL,
  role_b STRING NOT NULL,
  relation STRING NOT NULL,
  games INT64 NOT NULL,
  wins INT64 NOT NULL,
  elo_sum FLOAT64 NOT NULL
)
PARTITION BY match_date
CLUSTER BY relation, champ_a, champ_b;
