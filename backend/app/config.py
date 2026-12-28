from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    storage_backend: str = "duckdb"
    duckdb_path: str = "../data/leaguedata.duckdb"
    parquet_dir: str = "../data/parquet"

    gcp_project_id: str = ""
    bq_dataset: str = "league_meta_lab"
    gcs_bucket: str = ""

    riot_api_key: str = ""

    auth_password: str = "leaguedata"  # noqa: S105 - local dev fallback, overridden by Secret Manager in prod
    auth_secret: str = "dev-secret-change-in-production-league-meta-lab"  # noqa: S105 - local dev fallback, overridden by Secret Manager in prod
    disable_auth: bool = False
    cookie_secure: bool = False

    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def resolved_duckdb_path(self) -> Path:
        p = Path(self.duckdb_path)
        if not p.is_absolute():
            p = (Path(__file__).resolve().parent.parent / p).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def resolved_parquet_dir(self) -> Path:
        p = Path(self.parquet_dir)
        if not p.is_absolute():
            p = (Path(__file__).resolve().parent.parent / p).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
