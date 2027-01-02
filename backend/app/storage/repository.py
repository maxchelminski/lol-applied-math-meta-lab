"""Shared SQL analytics repository for DuckDB (local) and BigQuery (cloud)."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

import duckdb
import pandas as pd

from app.config import Settings, get_settings
from app.storage.schema import DUCKDB_DDL

TIER_ORDER = [
    "IRON",
    "BRONZE",
    "SILVER",
    "GOLD",
    "PLATINUM",
    "EMERALD",
    "DIAMOND",
    "MASTER",
    "GRANDMASTER",
    "CHALLENGER",
]

TIER_GROUPS: dict[str, list[str]] = {
    "IRON-SILVER": TIER_ORDER[0:3],
    "GOLD-PLATINUM": TIER_ORDER[3:5],
    "GOLD+": TIER_ORDER[3:],
    "PLATINUM+": TIER_ORDER[4:],
    "EMERALD+": TIER_ORDER[5:],
    "DIAMOND+": TIER_ORDER[6:],
    "MASTER+": TIER_ORDER[7:],
}

CONTEXT_CLAUSES: dict[str, str] = {
    "ahead": " AND game_state_context = 'ahead'",
    "behind": " AND game_state_context = 'behind'",
}

_LIVE_MATCH_ID_RE = re.compile(r"^[A-Z0-9]+_\d{8,}$")
_HALF = 2.0

_CHAMP_PARTICIPANT_COLS = (
    "champion_id, role, win, kills, deaths, assists, keystone_id, secondary_tree_id, "
    "primary_rune_1, primary_rune_2, primary_rune_3, secondary_rune_1, secondary_rune_2, "
    "stat_offense, stat_flex, stat_defense, mastery_points, champ_games_played"
)
_CHAMP_ITEM_COLS = "match_id, champion_id, role, slot_index, item_id, win, wp_before, wpa, game_state_context"
_CHAMP_ITEM_JOIN_COLS = (
    "ie.match_id, ie.champion_id, ie.role, ie.slot_index, ie.item_id, "
    "ie.win, ie.wp_before, ie.wpa, ie.game_state_context"
)
_PARTITION_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ALLOWED_PARTITION_TABLES = ("item_events_scored", "scaling_minute_scored")
_CHAMP_SCALING_COLS = "champion_id, minute, delta_wp_per_min, champ_level"

_DUCKDB_MIGRATIONS = [
    "ALTER TABLE participants ADD COLUMN IF NOT EXISTS primary_rune_1 INTEGER DEFAULT 0",
    "ALTER TABLE participants ADD COLUMN IF NOT EXISTS primary_rune_2 INTEGER DEFAULT 0",
    "ALTER TABLE participants ADD COLUMN IF NOT EXISTS primary_rune_3 INTEGER DEFAULT 0",
    "ALTER TABLE participants ADD COLUMN IF NOT EXISTS secondary_rune_1 INTEGER DEFAULT 0",
    "ALTER TABLE participants ADD COLUMN IF NOT EXISTS secondary_rune_2 INTEGER DEFAULT 0",
    "ALTER TABLE participants ADD COLUMN IF NOT EXISTS stat_offense INTEGER DEFAULT 0",
    "ALTER TABLE participants ADD COLUMN IF NOT EXISTS stat_flex INTEGER DEFAULT 0",
    "ALTER TABLE participants ADD COLUMN IF NOT EXISTS stat_defense INTEGER DEFAULT 0",
    "ALTER TABLE scaling_minute_scored ADD COLUMN IF NOT EXISTS champ_level INTEGER DEFAULT 1",
]


def expand_tiers(tier: str | None) -> list[str] | None:
    if not tier or tier.upper() == "ALL":
        return None
    t = tier.upper()
    if t in TIER_GROUPS:
        return TIER_GROUPS[t]
    return [t] if t in TIER_ORDER else None


@dataclass(frozen=True)
class QueryFilters:
    start_date: str | None = None
    end_date: str | None = None
    tier: str | None = None
    region: str | None = None
    role: str | None = None


class DateBounds(TypedDict):
    min_date: str | None
    max_date: str | None
    total_matches: int
    regions: list[str]
    data_source: Literal["demo", "live"]


def detect_data_source(sample_match_ids: list[str]) -> Literal["demo", "live"]:
    """Return 'demo' if sampled match IDs look synthetic, else 'live'."""
    if not sample_match_ids:
        return "demo"
    live_count = sum(1 for mid in sample_match_ids if _LIVE_MATCH_ID_RE.match(str(mid)))
    return "live" if live_count >= len(sample_match_ids) / _HALF else "demo"


class AnalyticsRepository(ABC):
    """Shared SQL query implementation; subclasses supply dialect wiring only."""

    _win_expr: str = "CAST(p.win AS INTEGER)"
    _win_col_expr: str = "CAST(win AS INTEGER)"
    _float_type: str = "DOUBLE"
    _int_type: str = "INTEGER"

    @abstractmethod
    def _table(self, name: str) -> str: ...

    @abstractmethod
    def _param(self, name: str, typ: str, value: Any) -> Any: ...

    @abstractmethod
    def _placeholder(self, name: str) -> str: ...

    @abstractmethod
    def _where_clause(
        self,
        filters: QueryFilters,
        alias: str = "",
        include_role: bool = True,
        role_col: str = "role",
    ) -> tuple[str, list[Any]]: ...

    @abstractmethod
    def _run_query(self, sql: str, params: list[Any]) -> pd.DataFrame: ...

    @abstractmethod
    def replace_table(self, table_name: str, df: pd.DataFrame) -> None: ...

    def _add_champ_filter(self, where: str, params: list[Any], col: str, champion_id: int | None) -> tuple[str, list[Any]]:
        if champion_id is None:
            return where, params
        return f"{where} AND {col} = {self._placeholder('champ_id')}", [*params, self._param("champ_id", "INT64", champion_id)]

    def _date_filter_sql(self, filters: QueryFilters, alias: str, prefix: str) -> tuple[str, list[Any]]:
        sql = ""
        params: list[Any] = []
        if filters.start_date:
            pname = f"{prefix}_start_date"
            sql += f" AND {alias}.match_date >= {self._placeholder(pname)}"
            params.append(self._param(pname, "DATE", filters.start_date))
        if filters.end_date:
            pname = f"{prefix}_end_date"
            sql += f" AND {alias}.match_date <= {self._placeholder(pname)}"
            params.append(self._param(pname, "DATE", filters.end_date))
        return sql, params

    def get_date_bounds(self) -> DateBounds:
        t_matches = self._table("matches")
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_bounds = pool.submit(self._run_query, f"SELECT MIN(match_date) AS min_d, MAX(match_date) AS max_d, COUNT(*) AS cnt FROM {t_matches}", [])  # noqa: S608 - fixed identifier from _table()
            f_regs = pool.submit(self._run_query, f"SELECT DISTINCT region FROM {t_matches} ORDER BY region", [])  # noqa: S608 - fixed identifier from _table()
            f_sample = pool.submit(self._run_query, f"SELECT match_id FROM {t_matches} LIMIT 10", [])  # noqa: S608 - fixed identifier from _table()
            df, reg_df, sample_df = f_bounds.result(), f_regs.result(), f_sample.result()
        sample_ids = [str(x) for x in sample_df["match_id"].tolist()] if len(sample_df) else []
        row = df.iloc[0] if len(df) else None
        return {
            "min_date": str(row["min_d"]) if row is not None and pd.notna(row["min_d"]) else None,
            "max_date": str(row["max_d"]) if row is not None and pd.notna(row["max_d"]) else None,
            "total_matches": int(row["cnt"]) if row is not None else 0,
            "regions": [str(r) for r in reg_df["region"].tolist()] if len(reg_df) else ["na1", "euw1", "kr"],
            "data_source": detect_data_source(sample_ids),
        }

    def fetch_participants(self, filters: QueryFilters, champion_id: int | None = None) -> pd.DataFrame:
        where, params = self._add_champ_filter(*self._where_clause(filters), "champion_id", champion_id)
        cols = _CHAMP_PARTICIPANT_COLS if champion_id is not None else "*"
        return self._run_query(f"SELECT {cols} FROM {self._table('participants')} WHERE {where}", params)  # noqa: S608 - parameterized where clause + static column list

    def fetch_participant_summary(self, filters: QueryFilters) -> pd.DataFrame:
        where, params = self._where_clause(filters)
        sql = (
            f"SELECT champion_id, role, COUNT(*) AS games, SUM({self._win_col_expr}) AS wins, "  # noqa: S608 - parameterized where clause
            "AVG(kills) AS kills, AVG(deaths) AS deaths, AVG(assists) AS assists "
            f"FROM {self._table('participants')} WHERE {where} GROUP BY champion_id, role"
        )
        return self._run_query(sql, params)

    def fetch_match_count(self, filters: QueryFilters) -> int:
        where, params = self._where_clause(filters)
        df = self._run_query(f"SELECT COUNT(DISTINCT match_id) AS cnt FROM {self._table('participants')} WHERE {where}", params)  # noqa: S608 - parameterized where clause
        return int(df.iloc[0]["cnt"]) if len(df) and pd.notna(df.iloc[0]["cnt"]) else 0

    def fetch_scaling_summary(self, filters: QueryFilters) -> pd.DataFrame:
        where, params = self._where_clause(filters)
        lvl_sql = (
            f"SELECT champion_id, role, CAST(champ_level AS {self._int_type}) AS lvl, "  # noqa: S608 - parameterized where clause + static int type
            "COUNT(*) AS games, AVG(delta_wp_per_min) AS val_mean "
            f"FROM {self._table('scaling_minute_scored')} "
            f"WHERE {where} AND delta_wp_per_min != 0 AND champ_level IS NOT NULL AND champ_level > 0 "
            "GROUP BY champion_id, role, lvl"
        )
        df = self._run_query(lvl_sql, params)
        if not df.empty:
            return df
        sql = (
            "SELECT champion_id, role, minute, COUNT(*) AS games, AVG(delta_wp_per_min) AS val_mean "  # noqa: S608 - parameterized where clause
            f"FROM {self._table('scaling_minute_scored')} WHERE {where} AND delta_wp_per_min != 0 "
            "GROUP BY champion_id, role, minute"
        )
        return self._run_query(sql, params)

    def fetch_scaling_minute_agg(self, filters: QueryFilters, champion_id: int) -> pd.DataFrame:
        where, params = self._add_champ_filter(*self._where_clause(filters), "champion_id", champion_id)
        base_sql = (
            "SELECT minute, COUNT(*) AS games, AVG(delta_wp_per_min) AS val_mean, "  # noqa: S608 - parameterized where clause + static float type
            f"AVG(CAST(champ_level AS {self._float_type})) AS avg_level "
            f"FROM {self._table('scaling_minute_scored')} WHERE {where}"
        )
        df = self._run_query(f"{base_sql} AND delta_wp_per_min != 0 GROUP BY minute ORDER BY minute", params)
        if df.empty:
            df = self._run_query(f"{base_sql} GROUP BY minute ORDER BY minute", params)
        return df

    def fetch_scaling_level_agg(self, filters: QueryFilters, champion_id: int) -> pd.DataFrame:
        where, params = self._add_champ_filter(*self._where_clause(filters), "champion_id", champion_id)
        sql = (
            f"SELECT CAST(champ_level AS {self._int_type}) AS lvl, COUNT(*) AS games, "  # noqa: S608 - parameterized where clause + static int/float type
            f"AVG(delta_wp_per_min) AS val_mean, AVG(CAST(minute AS {self._float_type})) AS avg_minute "
            f"FROM {self._table('scaling_minute_scored')} "
            f"WHERE {where} AND delta_wp_per_min != 0 AND champ_level IS NOT NULL AND champ_level > 0 "
            "GROUP BY lvl ORDER BY lvl"
        )
        return self._run_query(sql, params)

    def fetch_match_duration_agg(self, filters: QueryFilters, champion_id: int) -> pd.DataFrame:
        where, params = self._add_champ_filter(*self._where_clause(filters, alias="p"), "p.champion_id", champion_id)
        m_date_sql, m_date_params = self._date_filter_sql(filters, "m", "m")
        params.extend(m_date_params)
        sql = (
            f"SELECT CAST(ROUND(m.duration_sec / 300.0) * 5 AS {self._int_type}) AS minute_bucket, "  # noqa: S608 - parameterized where clause + static types
            f"COUNT(*) AS games, SUM({self._win_expr}) AS wins "
            f"FROM {self._table('participants')} p "
            f"JOIN {self._table('matches')} m ON m.match_id = p.match_id{m_date_sql} "
            f"WHERE {where} "
            "GROUP BY minute_bucket"
        )
        return self._run_query(sql, params)

    def fetch_mastery_summary(self, filters: QueryFilters) -> pd.DataFrame:
        where, params = self._where_clause(filters)
        sql = (
            "SELECT champion_id, role, "  # noqa: S608 - parameterized where clause
            "CASE WHEN mastery_points > 0 THEN "
            "CASE WHEN mastery_points < 5000 THEN '<5k' "
            "WHEN mastery_points < 25000 THEN '5k–25k' "
            "WHEN mastery_points < 100000 THEN '25k–100k' "
            "ELSE '100k+' END "
            "ELSE "
            "CASE WHEN champ_games_played <= 5 THEN '1–5' "
            "WHEN champ_games_played <= 20 THEN '6–20' "
            "WHEN champ_games_played <= 50 THEN '21–50' "
            "WHEN champ_games_played <= 150 THEN '51–150' "
            "ELSE '150+' END "
            f"END AS bucket, COUNT(*) AS games, SUM({self._win_col_expr}) AS wins "
            f"FROM {self._table('participants')} WHERE {where} GROUP BY champion_id, role, bucket"
        )
        return self._run_query(sql, params)

    def fetch_item_events(
        self,
        filters: QueryFilters,
        champion_id: int | None = None,
        context: str = "all",
    ) -> pd.DataFrame:
        where, params = self._add_champ_filter(*self._where_clause(filters), "champion_id", champion_id)
        where += CONTEXT_CLAUSES.get((context or "all").lower(), "")
        cols = _CHAMP_ITEM_COLS if champion_id is not None else "*"
        return self._run_query(f"SELECT {cols} FROM {self._table('item_events_scored')} WHERE {where}", params)  # noqa: S608 - parameterized where + static CONTEXT_CLAUSES and column list

    def fetch_item_slot_summary(self, filters: QueryFilters, champion_id: int) -> pd.DataFrame:
        where, params = self._add_champ_filter(*self._where_clause(filters), "champion_id", champion_id)
        sql = (
            "SELECT game_state_context, slot_index, item_id, COUNT(*) AS games, "  # noqa: S608 - parameterized where clause
            "AVG(wpa) AS wpa_mean, STDDEV_SAMP(wpa) AS wpa_std, "
            f"AVG(wp_before) AS initial_wp_mean, SUM({self._win_col_expr}) AS wins "
            f"FROM {self._table('item_events_scored')} WHERE {where} "
            "GROUP BY game_state_context, slot_index, item_id"
        )
        return self._run_query(sql, params)

    def fetch_rune_summary(self, filters: QueryFilters, champion_id: int) -> pd.DataFrame:
        where, params = self._add_champ_filter(*self._where_clause(filters), "champion_id", champion_id)
        sql = (
            f"WITH base AS (SELECT {self._win_col_expr} AS w, "  # noqa: S608 - parameterized where clause + static column names
            "keystone_id, primary_rune_1, primary_rune_2, primary_rune_3, "
            "secondary_tree_id, secondary_rune_1, secondary_rune_2, "
            "stat_offense, stat_flex, stat_defense "
            f"FROM {self._table('participants')} WHERE {where}) "
            "SELECT 'keystone_id' AS slot_kind, 0 AS parent_id, keystone_id AS rune_id, COUNT(*) AS games, SUM(w) AS wins FROM base WHERE keystone_id > 0 GROUP BY keystone_id "
            "UNION ALL SELECT 'primary_rune_1', 0, primary_rune_1, COUNT(*), SUM(w) FROM base WHERE primary_rune_1 > 0 GROUP BY primary_rune_1 "
            "UNION ALL SELECT 'primary_rune_2', 0, primary_rune_2, COUNT(*), SUM(w) FROM base WHERE primary_rune_2 > 0 GROUP BY primary_rune_2 "
            "UNION ALL SELECT 'primary_rune_3', 0, primary_rune_3, COUNT(*), SUM(w) FROM base WHERE primary_rune_3 > 0 GROUP BY primary_rune_3 "
            "UNION ALL SELECT 'secondary_tree_id', 0, secondary_tree_id, COUNT(*), SUM(w) FROM base WHERE secondary_tree_id > 0 GROUP BY secondary_tree_id "
            "UNION ALL SELECT 'secondary_rune', secondary_tree_id, secondary_rune_1, COUNT(*), SUM(w) FROM base WHERE secondary_rune_1 > 0 GROUP BY secondary_tree_id, secondary_rune_1 "
            "UNION ALL SELECT 'secondary_rune', secondary_tree_id, secondary_rune_2, COUNT(*), SUM(w) FROM base WHERE secondary_rune_2 > 0 GROUP BY secondary_tree_id, secondary_rune_2 "
            "UNION ALL SELECT 'stat_offense', 0, stat_offense, COUNT(*), SUM(w) FROM base WHERE stat_offense > 0 GROUP BY stat_offense "
            "UNION ALL SELECT 'stat_flex', 0, stat_flex, COUNT(*), SUM(w) FROM base WHERE stat_flex > 0 GROUP BY stat_flex "
            "UNION ALL SELECT 'stat_defense', 0, stat_defense, COUNT(*), SUM(w) FROM base WHERE stat_defense > 0 GROUP BY stat_defense"
        )
        return self._run_query(sql, params)

    def fetch_scaling_minutes(self, filters: QueryFilters, champion_id: int | None = None) -> pd.DataFrame:
        where, params = self._add_champ_filter(*self._where_clause(filters), "champion_id", champion_id)
        cols = _CHAMP_SCALING_COLS if champion_id is not None else "*"
        return self._run_query(f"SELECT {cols} FROM {self._table('scaling_minute_scored')} WHERE {where}", params)  # noqa: S608 - parameterized where clause + static column list

    def fetch_pair_stats(
        self,
        filters: QueryFilters,
        relation: str | None = None,
        champion_id: int | None = None,
        min_games: int = 1,
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters, role_col="role_a")
        if relation:
            where += f" AND relation = {self._placeholder('relation')}"
            params.append(self._param("relation", "STRING", relation))
        where, params = self._add_champ_filter(where, params, "champ_a", champion_id)
        base_sql = (
            "SELECT champ_a, role_a, champ_b, role_b, relation, "  # noqa: S608 - parameterized where clause
            "SUM(games) AS games, SUM(wins) AS wins "
            f"FROM {self._table('pair_stats_daily')} WHERE {where} "
            "GROUP BY champ_a, role_a, champ_b, role_b, relation"
        )
        if min_games > 1:
            params.append(self._param("min_games", "INT64", min_games))
            sql = f"SELECT * FROM ({base_sql}) AS agg WHERE agg.games >= {self._placeholder('min_games')}"  # noqa: S608 - static subquery wrapper
        else:
            sql = base_sql
        return self._run_query(sql, params)

    def fetch_match_durations(self, filters: QueryFilters, champion_id: int | None = None) -> pd.DataFrame:
        where, params = self._add_champ_filter(*self._where_clause(filters, alias="p"), "p.champion_id", champion_id)
        m_date_sql, m_date_params = self._date_filter_sql(filters, "m", "m")
        params.extend(m_date_params)
        sql = (
            f"SELECT p.champion_id, p.role, m.duration_sec / 60.0 AS duration_min, {self._win_expr} AS win "  # noqa: S608 - parameterized where clause + static win expr
            f"FROM {self._table('participants')} p "
            f"JOIN {self._table('matches')} m ON m.match_id = p.match_id{m_date_sql} "
            f"WHERE {where}"
        )
        return self._run_query(sql, params)

    def fetch_matchup_item_events(
        self,
        filters: QueryFilters,
        champ_a: int,
        champ_b: int,
        *,
        role_a: str | None = None,
        role_b: str | None = None,
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters, alias="ie", include_role=False)
        pa_date_sql, pa_date_params = self._date_filter_sql(filters, "pa", "pa")
        pb_date_sql, pb_date_params = self._date_filter_sql(filters, "pb", "pb")
        params.extend(pa_date_params)
        params.extend(pb_date_params)
        params.extend([self._param("champ_b", "INT64", champ_b), self._param("champ_a", "INT64", champ_a)])
        extra = ""
        if role_a and role_a.upper() != "ALL":
            extra += f" AND pa.role = {self._placeholder('role_a')}"
            params.append(self._param("role_a", "STRING", role_a.upper()))
        if role_b and role_b.upper() != "ALL":
            extra += f" AND pb.role = {self._placeholder('role_b')}"
            params.append(self._param("role_b", "STRING", role_b.upper()))
        sql = (
            f"SELECT {_CHAMP_ITEM_JOIN_COLS} FROM {self._table('item_events_scored')} ie "  # noqa: S608 - parameterized where clause + static column list
            f"JOIN {self._table('participants')} pa ON pa.match_id = ie.match_id AND pa.champion_id = ie.champion_id{pa_date_sql} "
            f"JOIN {self._table('participants')} pb ON pb.match_id = ie.match_id AND pb.team_id != pa.team_id{pb_date_sql} "
            f"AND pb.champion_id = {self._placeholder('champ_b')} "
            f"WHERE {where} AND ie.champion_id = {self._placeholder('champ_a')}{extra}"
        )
        return self._run_query(sql, params)

    def fetch_matchup_tier_breakdown(
        self,
        filters: QueryFilters,
        champ_a: int,
        champ_b: int,
        *,
        role_a: str | None = None,
        role_b: str | None = None,
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters, include_role=False)
        params.extend([self._param("champ_a", "INT64", champ_a), self._param("champ_b", "INT64", champ_b)])
        extra = ""
        if role_a and role_a.upper() != "ALL":
            extra += f" AND role_a = {self._placeholder('role_a')}"
            params.append(self._param("role_a", "STRING", role_a.upper()))
        if role_b and role_b.upper() != "ALL":
            extra += f" AND role_b = {self._placeholder('role_b')}"
            params.append(self._param("role_b", "STRING", role_b.upper()))
        sql = (
            f"SELECT avg_tier, SUM(games) AS games, SUM(wins) AS wins "  # noqa: S608 - parameterized where clause
            f"FROM {self._table('pair_stats_daily')} "
            f"WHERE {where} AND relation = 'counter' "
            f"AND champ_a = {self._placeholder('champ_a')} AND champ_b = {self._placeholder('champ_b')}{extra} "
            "GROUP BY avg_tier"
        )
        return self._run_query(sql, params)


class DuckDBRepository(AnalyticsRepository):
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        with duckdb.connect(self.db_path) as con:
            for ddl in DUCKDB_DDL:
                con.execute(ddl)
            for mig in _DUCKDB_MIGRATIONS:
                con.execute(mig)

    def _table(self, name: str) -> str:
        return name

    def _param(self, name: str, typ: str, value: Any) -> Any:
        return value

    def _placeholder(self, name: str) -> str:
        return "?"

    def _where_clause(
        self,
        filters: QueryFilters,
        alias: str = "",
        include_role: bool = True,
        role_col: str = "role",
    ) -> tuple[str, list[Any]]:
        p = f"{alias}." if alias else ""
        clauses: list[str] = ["1=1"]
        params: list[Any] = []
        if filters.start_date:
            clauses.append(f"{p}match_date >= ?")
            params.append(filters.start_date)
        if filters.end_date:
            clauses.append(f"{p}match_date <= ?")
            params.append(filters.end_date)
        tiers = expand_tiers(filters.tier)
        if tiers:
            clauses.append(f"{p}avg_tier IN ({', '.join(['?'] * len(tiers))})")
            params.extend(tiers)
        if filters.region and filters.region.upper() != "ALL":
            clauses.append(f"LOWER({p}region) = LOWER(?)")
            params.append(filters.region)
        if include_role and filters.role and filters.role.upper() != "ALL":
            clauses.append(f"UPPER({p}{role_col}) = UPPER(?)")
            params.append(filters.role)
        return " AND ".join(clauses), params

    def _run_query(self, sql: str, params: list[Any]) -> pd.DataFrame:
        with duckdb.connect(self.db_path) as con:
            return con.execute(sql, params).df()

    def replace_table(self, table_name: str, df: pd.DataFrame) -> None:
        with duckdb.connect(self.db_path) as con:
            con.register("_tmp_df", df)
            con.execute(f"DELETE FROM {table_name}")  # noqa: S608 - internal table name
            con.execute(f"INSERT INTO {table_name} SELECT * FROM _tmp_df")  # noqa: S608 - internal table name
            con.unregister("_tmp_df")


class BigQueryRepository(AnalyticsRepository):
    _win_expr = "IF(p.win, 1, 0)"
    _win_col_expr = "IF(win, 1, 0)"
    _float_type = "FLOAT64"
    _int_type = "INT64"

    def __init__(self, project_id: str, dataset: str) -> None:
        from google.cloud import bigquery

        self.bigquery = bigquery
        self.project_id = project_id
        self.dataset = dataset
        self.client = bigquery.Client(project=project_id)

    def _table(self, name: str) -> str:
        return f"`{self.project_id}.{self.dataset}.{name}`"

    def _param(self, name: str, typ: str, value: Any) -> Any:
        return self.bigquery.ScalarQueryParameter(name, typ, value)

    def _placeholder(self, name: str) -> str:
        return f"@{name}"

    def _where_clause(
        self,
        filters: QueryFilters,
        alias: str = "",
        include_role: bool = True,
        role_col: str = "role",
    ) -> tuple[str, list[Any]]:
        p = f"{alias}." if alias else ""
        clauses: list[str] = ["1=1"]
        params: list[Any] = []
        if filters.start_date:
            clauses.append(f"{p}match_date >= @start_date")
            params.append(self._param("start_date", "DATE", filters.start_date))
        if filters.end_date:
            clauses.append(f"{p}match_date <= @end_date")
            params.append(self._param("end_date", "DATE", filters.end_date))
        tiers = expand_tiers(filters.tier)
        if tiers:
            clauses.append(f"{p}avg_tier IN UNNEST(@tiers)")
            params.append(self.bigquery.ArrayQueryParameter("tiers", "STRING", tiers))
        if filters.region and filters.region.upper() != "ALL":
            clauses.append(f"LOWER({p}region) = LOWER(@region)")
            params.append(self._param("region", "STRING", filters.region))
        if include_role and filters.role and filters.role.upper() != "ALL":
            clauses.append(f"UPPER({p}{role_col}) = UPPER(@role)")
            params.append(self._param("role", "STRING", filters.role))
        return " AND ".join(clauses), params

    def _run_query(self, sql: str, params: list[Any]) -> pd.DataFrame:
        job_config = self.bigquery.QueryJobConfig(query_parameters=params)
        return self.client.query(sql, job_config=job_config).to_dataframe()

    def replace_table(self, table_name: str, df: pd.DataFrame) -> None:
        job_config = self.bigquery.LoadJobConfig(write_disposition=self.bigquery.WriteDisposition.WRITE_TRUNCATE)
        self.client.load_table_from_dataframe(df, f"{self.project_id}.{self.dataset}.{table_name}", job_config=job_config).result()

    def fetch_distinct_dates(self, table_name: str) -> list[str]:
        if table_name not in ("item_events_scored", "scaling_minute_scored"):
            msg = f"Unsupported partition table: {table_name}"
            raise ValueError(msg)
        sql = f"SELECT DISTINCT CAST(match_date AS STRING) AS d FROM {self._table(table_name)} ORDER BY d"  # noqa: S608 - allowlisted table name
        df = self._run_query(sql, [])
        return [str(v) for v in df["d"].tolist()] if not df.empty else []

    def fetch_training_sample(self, table_name: str, limit: int = 400_000) -> pd.DataFrame:
        if table_name not in ("item_events_scored", "scaling_minute_scored"):
            msg = f"Unsupported sample table: {table_name}"
            raise ValueError(msg)
        sql = (
            f"SELECT * FROM {self._table(table_name)} "  # noqa: S608 - allowlisted table name, parameterized limit
            "WHERE match_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 14 DAY) "
            "ORDER BY FARM_FINGERPRINT(match_id) LIMIT @lim"
        )
        return self._run_query(sql, [self._param("lim", "INT64", limit)])

    def replace_partition(self, table_name: str, match_date: str, df: pd.DataFrame) -> None:
        if table_name not in _ALLOWED_PARTITION_TABLES:
            msg = f"Unsupported partition table: {table_name}"
            raise ValueError(msg)
        if not _PARTITION_DATE_RE.fullmatch(match_date):
            msg = f"Invalid partition date format: {match_date}"
            raise ValueError(msg)
        part = match_date.replace("-", "")
        dest = f"{self.project_id}.{self.dataset}.{table_name}${part}"
        job_config = self.bigquery.LoadJobConfig(write_disposition=self.bigquery.WriteDisposition.WRITE_TRUNCATE)
        self.client.load_table_from_dataframe(df, dest, job_config=job_config).result()


_repo_instance: AnalyticsRepository | None = None


def get_repository(settings: Settings | None = None) -> AnalyticsRepository:
    global _repo_instance
    if _repo_instance is not None:
        return _repo_instance
    cfg = settings or get_settings()
    _repo_instance = (
        BigQueryRepository(cfg.gcp_project_id, cfg.bq_dataset)
        if cfg.storage_backend.lower() == "bigquery"
        else DuckDBRepository(str(cfg.resolved_duckdb_path))
    )
    return _repo_instance
