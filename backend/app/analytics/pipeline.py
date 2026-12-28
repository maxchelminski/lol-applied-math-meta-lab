"""Batch training & scoring pipeline for WPA and Causal Scaling models.

Supports both local DuckDB and production BigQuery (STORAGE_BACKEND=duckdb|bigquery).

Usage:
    python -m app.analytics.pipeline --train
"""

from __future__ import annotations

import argparse
import logging

from app.analytics.scaling import train_and_score_scaling
from app.analytics.wpa import train_and_score_item_wpa
from app.config import get_settings
from app.storage.repository import BigQueryRepository, DuckDBRepository, QueryFilters

logger = logging.getLogger(__name__)


def _replace_bq_table(repo: BigQueryRepository, table_name: str, df) -> None:
    table_id = f"{repo.project_id}.{repo.dataset}.{table_name}"
    job_config = repo.bigquery.LoadJobConfig(
        write_disposition=repo.bigquery.WriteDisposition.WRITE_TRUNCATE
    )
    job = repo.client.load_table_from_dataframe(df, table_id, job_config=job_config)
    job.result()


def run_training_pipeline() -> None:
    settings = get_settings()
    backend = settings.storage_backend.lower()
    empty_filters = QueryFilters()

    if backend == "bigquery":
        repo = BigQueryRepository(settings.gcp_project_id, settings.bq_dataset)
        replace_fn = lambda name, df: _replace_bq_table(repo, name, df)
    else:
        repo = DuckDBRepository(str(settings.resolved_duckdb_path))
        replace_fn = lambda name, df: repo.replace_table(name, df)

    logger.info("Loading item_events_scored (%s)...", backend)
    items_df = repo.fetch_item_events(empty_filters)
    if not items_df.empty:
        scored_items = train_and_score_item_wpa(items_df)
        replace_fn("item_events_scored", scored_items)
        logger.info(
            "Scored %d item events (WPA mean=%.4f, std=%.4f)",
            len(scored_items),
            scored_items["wpa"].mean(),
            scored_items["wpa"].std(),
        )
    else:
        logger.warning("item_events_scored is empty; skipping WPA training.")

    logger.info("Loading scaling_minute_scored (%s)...", backend)
    scaling_df = repo.fetch_scaling_minutes(empty_filters)
    if not scaling_df.empty:
        scored_scaling = train_and_score_scaling(scaling_df)
        replace_fn("scaling_minute_scored", scored_scaling)
        logger.info(
            "Scored %d scaling rows (residual mean=%.4f, std=%.4f)",
            len(scored_scaling),
            scored_scaling["causal_power_residual"].mean(),
            scored_scaling["causal_power_residual"].std(),
        )
    else:
        logger.warning("scaling_minute_scored is empty; skipping scaling training.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", action="store_true", help="Train and re-score WPA and scaling models.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.train:
        run_training_pipeline()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
