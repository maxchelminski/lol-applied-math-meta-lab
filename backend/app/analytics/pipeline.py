"""Batch training & scoring pipeline for WPA and Causal Scaling models.

Usage:
    python -m app.analytics.pipeline --train
"""

from __future__ import annotations

import argparse
import logging

from app.analytics.scaling import train_and_score_scaling
from app.analytics.wpa import train_and_score_item_wpa
from app.config import get_settings
from app.storage.repository import DuckDBRepository, QueryFilters

logger = logging.getLogger(__name__)


def run_training_pipeline() -> None:
    settings = get_settings()
    if settings.storage_backend.lower() != "duckdb":
        raise NotImplementedError("Cloud BigQuery training job reads from GCS Parquet via Cloud Run Job.")

    repo = DuckDBRepository(str(settings.resolved_duckdb_path))
    empty_filters = QueryFilters()

    logger.info("Loading item_events_scored...")
    items_df = repo.fetch_item_events(empty_filters)
    if not items_df.empty:
        scored_items = train_and_score_item_wpa(items_df)
        repo.replace_table("item_events_scored", scored_items)
        logger.info(
            "Scored %d item events (WPA mean=%.4f, std=%.4f)",
            len(scored_items),
            scored_items["wpa"].mean(),
            scored_items["wpa"].std(),
        )
    else:
        logger.warning("item_events_scored is empty; skipping WPA training.")

    logger.info("Loading scaling_minute_scored...")
    scaling_df = repo.fetch_scaling_minutes(empty_filters)
    if not scaling_df.empty:
        scored_scaling = train_and_score_scaling(scaling_df)
        repo.replace_table("scaling_minute_scored", scored_scaling)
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
