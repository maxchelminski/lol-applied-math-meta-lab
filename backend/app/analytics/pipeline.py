"""Batch training & scoring pipeline for WPA and Causal Scaling models.

Supports both local DuckDB and production BigQuery (STORAGE_BACKEND=duckdb|bigquery).

Usage:
    python -m app.analytics.pipeline --train
"""

from __future__ import annotations

import argparse
import gc
import logging

from app.analytics.scaling import train_and_score_scaling
from app.analytics.wpa import train_and_score_item_wpa
from app.config import get_settings
from app.storage.repository import QueryFilters, get_repository

logger = logging.getLogger(__name__)


def run_training_pipeline() -> None:
    settings = get_settings()
    repo = get_repository(settings)
    empty_filters = QueryFilters()

    logger.info("Loading item_events_scored (%s)...", settings.storage_backend)
    items_df = repo.fetch_item_events(empty_filters)
    if not items_df.empty:
        scored_items = train_and_score_item_wpa(items_df)
        del items_df
        gc.collect()
        repo.replace_table("item_events_scored", scored_items)
        logger.info(
            "Scored %d item events (WPA mean=%.4f, std=%.4f)",
            len(scored_items),
            scored_items["wpa"].mean(),
            scored_items["wpa"].std(),
        )
        del scored_items
        gc.collect()
    else:
        logger.warning("item_events_scored is empty; skipping WPA training.")

    logger.info("Loading scaling_minute_scored (%s)...", settings.storage_backend)
    scaling_df = repo.fetch_scaling_minutes(empty_filters)
    if not scaling_df.empty:
        scored_scaling = train_and_score_scaling(scaling_df)
        del scaling_df
        gc.collect()
        repo.replace_table("scaling_minute_scored", scored_scaling)
        logger.info(
            "Scored %d scaling rows (residual mean=%.4f, std=%.4f)",
            len(scored_scaling),
            scored_scaling["causal_power_residual"].mean(),
            scored_scaling["causal_power_residual"].std(),
        )
        del scored_scaling
        gc.collect()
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
