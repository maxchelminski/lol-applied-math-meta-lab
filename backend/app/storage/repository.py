"""Analytics repository abstraction with DuckDB (local) and BigQuery (cloud) implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import re
from typing import Any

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
    "GOLD+": ["GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER"],
    "PLATINUM+": ["PLATINUM", "EMERALD", "DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER"],
    "EMERALD+": ["EMERALD", "DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER"],
    "DIAMOND+": ["DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER"],
    "MASTER+": ["MASTER", "GRANDMASTER", "CHALLENGER"],
}


def expand_tiers(tier: str | None) -> list[str] | None:
    if not tier or tier.upper() == "ALL":
        return None
    t = tier.upper()
    if t in TIER_GROUPS:
        return TIER_GROUPS[t]
    if t in TIER_ORDER:
        return [t]
    return None


@dataclass
class QueryFilters:
    start_date: str | None = None
    end_date: str | None = None
    tier: str | None = None
    region: str | None = None
    role: str | None = None


_LIVE_MATCH_ID_RE = re.compile(r"^[A-Z0-9]+_\d{8,}$")


def detect_data_source(sample_match_ids: list[str]) -> str:
    """Return 'demo' if sampled match IDs look synthetic, else 'live'."""
    if not sample_match_ids:
        return "demo"
    live_count = sum(1 for mid in sample_match_ids if _LIVE_MATCH_ID_RE.match(str(mid)))
    return "live" if live_count >= len(sample_match_ids) / 2 else "demo"


class AnalyticsRepository(ABC):
    @abstractmethod
    def get_date_bounds(self) -> dict[str, Any]:
        ...

    @abstractmethod
    def fetch_participants(self, filters: QueryFilters, champion_id: int | None = None) -> pd.DataFrame:
        ...

    @abstractmethod
    def fetch_item_events(
        self,
        filters: QueryFilters,
        champion_id: int | None = None,
        context: str = "all",
    ) -> pd.DataFrame:
        ...

    @abstractmethod
    def fetch_scaling_minutes(
        self,
        filters: QueryFilters,
        champion_id: int | None = None,
    ) -> pd.DataFrame:
        ...

    @abstractmethod
    def fetch_pair_stats(
        self,
        filters: QueryFilters,
        relation: str | None = None,
        champion_id: int | None = None,
    ) -> pd.DataFrame:
        ...

    @abstractmethod
    def fetch_match_durations(self, filters: QueryFilters, champion_id: int | None = None) -> pd.DataFrame:
        ...

    @abstractmethod
    def fetch_matchup_item_events(
        self,
        filters: QueryFilters,
        champ_a: int,
        champ_b: int,
    ) -> pd.DataFrame:
        ...

    @abstractmethod
    def fetch_matchup_tier_breakdown(
        self,
        filters: QueryFilters,
        champ_a: int,
        champ_b: int,
    ) -> pd.DataFrame:
        ...


class DuckDBRepository(AnalyticsRepository):
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self.ensure_schema()

    def _connect(self) -> duckdb.DuckDBPyConnection:
        return duckdb.connect(self.db_path)

    def ensure_schema(self) -> None:
        with self._connect() as con:
            for ddl in DUCKDB_DDL:
                con.execute(ddl)

    def _where_clause(
        self,
        filters: QueryFilters,
        alias: str = "",
        include_role: bool = True,
        role_col: str = "role",
    ) -> tuple[str, list[Any]]:
        prefix = f"{alias}." if alias else ""
        clauses: list[str] = ["1=1"]
        params: list[Any] = []
        if filters.start_date:
            clauses.append(f"{prefix}match_date >= ?")
            params.append(filters.start_date)
        if filters.end_date:
            clauses.append(f"{prefix}match_date <= ?")
            params.append(filters.end_date)
        tiers = expand_tiers(filters.tier)
        if tiers:
            placeholders = ", ".join(["?"] * len(tiers))
            clauses.append(f"{prefix}avg_tier IN ({placeholders})")
            params.extend(tiers)
        if filters.region and filters.region.upper() != "ALL":
            clauses.append(f"LOWER({prefix}region) = LOWER(?)")
            params.append(filters.region)
        if include_role and filters.role and filters.role.upper() != "ALL":
            clauses.append(f"UPPER({prefix}{role_col}) = UPPER(?)")
            params.append(filters.role)
        return " AND ".join(clauses), params

    def get_date_bounds(self) -> dict[str, Any]:
        with self._connect() as con:
            row = con.execute(
                "SELECT MIN(match_date), MAX(match_date), COUNT(*) FROM matches"
            ).fetchone()
            regions = [
                r[0]
                for r in con.execute("SELECT DISTINCT region FROM matches ORDER BY region").fetchall()
            ]
            sample_ids = [
                str(r[0])
                for r in con.execute("SELECT match_id FROM matches LIMIT 10").fetchall()
            ]
        return {
            "min_date": str(row[0]) if row and row[0] else None,
            "max_date": str(row[1]) if row and row[1] else None,
            "total_matches": int(row[2]) if row else 0,
            "regions": regions or ["na1", "euw1", "kr"],
            "data_source": detect_data_source(sample_ids),
        }

    def fetch_participants(self, filters: QueryFilters, champion_id: int | None = None) -> pd.DataFrame:
        where, params = self._where_clause(filters)
        if champion_id is not None:
            where += " AND champion_id = ?"
            params.append(champion_id)
        sql = f"SELECT * FROM participants WHERE {where}"
        with self._connect() as con:
            return con.execute(sql, params).df()

    def fetch_item_events(
        self,
        filters: QueryFilters,
        champion_id: int | None = None,
        context: str = "all",
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters)
        if champion_id is not None:
            where += " AND champion_id = ?"
            params.append(champion_id)
        ctx = (context or "all").lower()
        if ctx == "ahead":
            where += " AND game_state_context = 'ahead'"
        elif ctx == "behind":
            where += " AND game_state_context = 'behind'"
        elif ctx == "vs_tank":
            where += " AND enemy_armor_heavy = TRUE"
        elif ctx == "vs_ap":
            where += " AND enemy_ap_heavy = TRUE"
        elif ctx == "vs_healing":
            where += " AND enemy_healing_heavy = TRUE"
        sql = f"SELECT * FROM item_events_scored WHERE {where}"
        with self._connect() as con:
            return con.execute(sql, params).df()

    def fetch_scaling_minutes(
        self,
        filters: QueryFilters,
        champion_id: int | None = None,
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters)
        if champion_id is not None:
            where += " AND champion_id = ?"
            params.append(champion_id)
        sql = f"SELECT * FROM scaling_minute_scored WHERE {where}"
        with self._connect() as con:
            return con.execute(sql, params).df()

    def fetch_pair_stats(
        self,
        filters: QueryFilters,
        relation: str | None = None,
        champion_id: int | None = None,
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters, role_col="role_a")
        if relation:
            where += " AND relation = ?"
            params.append(relation)
        if champion_id is not None:
            where += " AND champ_a = ?"
            params.append(champion_id)
        sql = f"""
            SELECT
                champ_a,
                role_a,
                champ_b,
                role_b,
                relation,
                SUM(games) AS games,
                SUM(wins) AS wins,
                SUM(elo_sum) AS elo_sum
            FROM pair_stats_daily
            WHERE {where}
            GROUP BY champ_a, role_a, champ_b, role_b, relation
        """
        with self._connect() as con:
            return con.execute(sql, params).df()

    def fetch_match_durations(self, filters: QueryFilters, champion_id: int | None = None) -> pd.DataFrame:
        where, params = self._where_clause(filters, alias="p")
        if champion_id is not None:
            where += " AND p.champion_id = ?"
            params.append(champion_id)
        sql = f"""
            SELECT
                p.champion_id,
                p.role,
                m.duration_sec / 60.0 AS duration_min,
                CAST(p.win AS INTEGER) AS win
            FROM participants p
            JOIN matches m ON m.match_id = p.match_id
            WHERE {where}
        """
        with self._connect() as con:
            return con.execute(sql, params).df()

    def fetch_matchup_item_events(
        self,
        filters: QueryFilters,
        champ_a: int,
        champ_b: int,
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters, alias="ie", include_role=False)
        sql = f"""
            SELECT ie.*
            FROM item_events_scored ie
            JOIN participants pa
              ON pa.match_id = ie.match_id AND pa.champion_id = ie.champion_id
            JOIN participants pb
              ON pb.match_id = ie.match_id AND pb.team_id != pa.team_id AND pb.champion_id = ?
            WHERE {where} AND ie.champion_id = ?
        """
        full_params = [champ_b, *params, champ_a]
        with self._connect() as con:
            return con.execute(sql, full_params).df()

    def fetch_matchup_tier_breakdown(
        self,
        filters: QueryFilters,
        champ_a: int,
        champ_b: int,
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters, include_role=False)
        sql = f"""
            SELECT
                avg_tier,
                SUM(games) AS games,
                SUM(wins) AS wins
            FROM pair_stats_daily
            WHERE {where} AND relation = 'counter' AND champ_a = ? AND champ_b = ?
            GROUP BY avg_tier
        """
        with self._connect() as con:
            return con.execute(sql, [*params, champ_a, champ_b]).df()

    def replace_table(self, table_name: str, df: pd.DataFrame) -> None:
        with self._connect() as con:
            con.register("_tmp_df", df)
            con.execute(f"DELETE FROM {table_name}")
            con.execute(f"INSERT INTO {table_name} SELECT * FROM _tmp_df")
            con.unregister("_tmp_df")


class BigQueryRepository(AnalyticsRepository):
    """Production BigQuery repository using partitioned/clustered tables."""

    def __init__(self, project_id: str, dataset: str) -> None:
        from google.cloud import bigquery

        self.bigquery = bigquery
        self.project_id = project_id
        self.dataset = dataset
        self.client = bigquery.Client(project=project_id)

    def _table(self, name: str) -> str:
        return f"`{self.project_id}.{self.dataset}.{name}`"

    def _where_clause(
        self,
        filters: QueryFilters,
        alias: str = "",
        include_role: bool = True,
        role_col: str = "role",
    ) -> tuple[str, list[Any]]:
        prefix = f"{alias}." if alias else ""
        clauses: list[str] = ["1=1"]
        params: list[Any] = []
        if filters.start_date:
            clauses.append(f"{prefix}match_date >= @start_date")
            params.append(self.bigquery.ScalarQueryParameter("start_date", "DATE", filters.start_date))
        if filters.end_date:
            clauses.append(f"{prefix}match_date <= @end_date")
            params.append(self.bigquery.ScalarQueryParameter("end_date", "DATE", filters.end_date))
        tiers = expand_tiers(filters.tier)
        if tiers:
            clauses.append(f"{prefix}avg_tier IN UNNEST(@tiers)")
            params.append(self.bigquery.ArrayQueryParameter("tiers", "STRING", tiers))
        if filters.region and filters.region.upper() != "ALL":
            clauses.append(f"LOWER({prefix}region) = LOWER(@region)")
            params.append(self.bigquery.ScalarQueryParameter("region", "STRING", filters.region))
        if include_role and filters.role and filters.role.upper() != "ALL":
            clauses.append(f"UPPER({prefix}{role_col}) = UPPER(@role)")
            params.append(self.bigquery.ScalarQueryParameter("role", "STRING", filters.role))
        return " AND ".join(clauses), params

    def _query(self, sql: str, params: list[Any]) -> pd.DataFrame:
        job_config = self.bigquery.QueryJobConfig(query_parameters=params)
        return self.client.query(sql, job_config=job_config).to_dataframe()

    def get_date_bounds(self) -> dict[str, Any]:
        sql = f"SELECT MIN(match_date) AS min_d, MAX(match_date) AS max_d, COUNT(*) AS cnt FROM {self._table('matches')}"
        df = self._query(sql, [])
        reg_df = self._query(f"SELECT DISTINCT region FROM {self._table('matches')} ORDER BY region", [])
        sample_df = self._query(f"SELECT match_id FROM {self._table('matches')} LIMIT 10", [])
        sample_ids = [str(x) for x in sample_df["match_id"].tolist()] if len(sample_df) else []
        return {
            "min_date": str(df.iloc[0]["min_d"]) if len(df) and pd.notna(df.iloc[0]["min_d"]) else None,
            "max_date": str(df.iloc[0]["max_d"]) if len(df) and pd.notna(df.iloc[0]["max_d"]) else None,
            "total_matches": int(df.iloc[0]["cnt"]) if len(df) else 0,
            "regions": reg_df["region"].tolist() if len(reg_df) else ["na1", "euw1", "kr"],
            "data_source": detect_data_source(sample_ids),
        }

    def fetch_participants(self, filters: QueryFilters, champion_id: int | None = None) -> pd.DataFrame:
        where, params = self._where_clause(filters)
        if champion_id is not None:
            where += " AND champion_id = @champ_id"
            params.append(self.bigquery.ScalarQueryParameter("champ_id", "INT64", champion_id))
        return self._query(f"SELECT * FROM {self._table('participants')} WHERE {where}", params)

    def fetch_item_events(
        self,
        filters: QueryFilters,
        champion_id: int | None = None,
        context: str = "all",
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters)
        if champion_id is not None:
            where += " AND champion_id = @champ_id"
            params.append(self.bigquery.ScalarQueryParameter("champ_id", "INT64", champion_id))
        ctx = (context or "all").lower()
        if ctx == "ahead":
            where += " AND game_state_context = 'ahead'"
        elif ctx == "behind":
            where += " AND game_state_context = 'behind'"
        elif ctx == "vs_tank":
            where += " AND enemy_armor_heavy = TRUE"
        elif ctx == "vs_ap":
            where += " AND enemy_ap_heavy = TRUE"
        elif ctx == "vs_healing":
            where += " AND enemy_healing_heavy = TRUE"
        return self._query(f"SELECT * FROM {self._table('item_events_scored')} WHERE {where}", params)

    def fetch_scaling_minutes(
        self,
        filters: QueryFilters,
        champion_id: int | None = None,
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters)
        if champion_id is not None:
            where += " AND champion_id = @champ_id"
            params.append(self.bigquery.ScalarQueryParameter("champ_id", "INT64", champion_id))
        return self._query(f"SELECT * FROM {self._table('scaling_minute_scored')} WHERE {where}", params)

    def fetch_pair_stats(
        self,
        filters: QueryFilters,
        relation: str | None = None,
        champion_id: int | None = None,
    ) -> pd.DataFrame:
        where, params = self._where_clause(filters, role_col="role_a")
        if relation:
            where += " AND relation = @relation"
            params.append(self.bigquery.ScalarQueryParameter("relation", "STRING", relation))
        if champion_id is not None:
            where += " AND champ_a = @champ_id"
            params.append(self.bigquery.ScalarQueryParameter("champ_id", "INT64", champion_id))
        sql = f"""
            SELECT champ_a, role_a, champ_b, role_b, relation, SUM(games) AS games, SUM(wins) AS wins, SUM(elo_sum) AS elo_sum
            FROM {self._table('pair_stats_daily')}
            WHERE {where}
            GROUP BY champ_a, role_a, champ_b, role_b, relation
        """
        return self._query(sql, params)

    def fetch_match_durations(self, filters: QueryFilters, champion_id: int | None = None) -> pd.DataFrame:
        where, params = self._where_clause(filters, alias="p")
        if champion_id is not None:
            where += " AND p.champion_id = @champ_id"
            params.append(self.bigquery.ScalarQueryParameter("champ_id", "INT64", champion_id))
        sql = f"""
            SELECT p.champion_id, p.role, m.duration_sec / 60.0 AS duration_min, IF(p.win, 1, 0) AS win
            FROM {self._table('participants')} p
            JOIN {self._table('matches')} m ON m.match_id = p.match_id
            WHERE {where}
        """
        return self._query(sql, params)

    def fetch_matchup_item_events(self, filters: QueryFilters, champ_a: int, champ_b: int) -> pd.DataFrame:
        where, params = self._where_clause(filters, alias="ie", include_role=False)
        params.append(self.bigquery.ScalarQueryParameter("champ_a", "INT64", champ_a))
        params.append(self.bigquery.ScalarQueryParameter("champ_b", "INT64", champ_b))
        sql = f"""
            SELECT ie.*
            FROM {self._table('item_events_scored')} ie
            JOIN {self._table('participants')} pa
              ON pa.match_id = ie.match_id AND pa.champion_id = ie.champion_id
            JOIN {self._table('participants')} pb
              ON pb.match_id = ie.match_id AND pb.team_id != pa.team_id AND pb.champion_id = @champ_b
            WHERE {where} AND ie.champion_id = @champ_a
        """
        return self._query(sql, params)

    def fetch_matchup_tier_breakdown(self, filters: QueryFilters, champ_a: int, champ_b: int) -> pd.DataFrame:
        where, params = self._where_clause(filters, include_role=False)
        params.append(self.bigquery.ScalarQueryParameter("champ_a", "INT64", champ_a))
        params.append(self.bigquery.ScalarQueryParameter("champ_b", "INT64", champ_b))
        sql = f"""
            SELECT avg_tier, SUM(games) AS games, SUM(wins) AS wins
            FROM {self._table('pair_stats_daily')}
            WHERE {where} AND relation = 'counter' AND champ_a = @champ_a AND champ_b = @champ_b
            GROUP BY avg_tier
        """
        return self._query(sql, params)


_repo_instance: AnalyticsRepository | None = None


def get_repository(settings: Settings | None = None) -> AnalyticsRepository:
    global _repo_instance
    if _repo_instance is not None:
        return _repo_instance
    cfg = settings or get_settings()
    if cfg.storage_backend.lower() == "bigquery":
        _repo_instance = BigQueryRepository(cfg.gcp_project_id, cfg.bq_dataset)
    else:
        _repo_instance = DuckDBRepository(str(cfg.resolved_duckdb_path))
    return _repo_instance
