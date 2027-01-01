"""Batch training & scoring pipeline for WPA and Causal Scaling models.

Supports both local DuckDB and production BigQuery (STORAGE_BACKEND=duckdb|bigquery).

Usage:
    python -m app.analytics.pipeline --train
"""

from __future__ import annotations

import argparse
import gc
import logging

from app.analytics.scaling import fit_scaling_oof_models, score_scaling_oof, train_and_score_scaling
from app.analytics.wpa import fit_wpa_oof_models, score_item_wpa_oof, train_and_score_item_wpa
from app.config import get_settings
from app.storage.repository import BigQueryRepository, QueryFilters, get_repository

logger = logging.getLogger(__name__)


def _run_bigquery_partitioned(repo: BigQueryRepository) -> None:
    """Fit 5-fold hash-OOF GBDT models on bounded sample, score 1 match_date partition at a time."""
    logger.info("Sampling item_events_scored for 5-fold OOF WPA fit (limit=400k)...")
    item_sample = repo.fetch_training_sample("item_events_scored", limit=400_000)
    wpa_models, wpa_slot_means = fit_wpa_oof_models(item_sample, n_folds=5)
    del item_sample
    gc.collect()
    if wpa_models:
        for d in repo.fetch_distinct_dates("item_events_scored"):
            day_df = repo.fetch_item_events(QueryFilters(start_date=d, end_date=d))
            if day_df.empty:
                continue
            scored = score_item_wpa_oof(day_df, wpa_models, slot_means=wpa_slot_means)
            repo.replace_partition("item_events_scored", d, scored)
            logger.info("OOF scored item_events_scored %s (%d rows, wpa_std=%.4f)", d, len(scored), scored["wpa"].std())
            del day_df, scored
            gc.collect()
    else:
        logger.warning("Insufficient item samples; skipping WPA training.")

    logger.info("Sampling scaling_minute_scored for 5-fold OOF scaling fit (limit=400k)...")
    sc_sample = repo.fetch_training_sample("scaling_minute_scored", limit=400_000)
    sc_models, sc_baselines = fit_scaling_oof_models(sc_sample, n_folds=5)
    del sc_sample
    gc.collect()
    if sc_models:
        for d in repo.fetch_distinct_dates("scaling_minute_scored"):
            day_df = repo.fetch_scaling_minutes(QueryFilters(start_date=d, end_date=d))
            if day_df.empty:
                continue
            scored = score_scaling_oof(day_df, sc_models, sc_baselines)
            repo.replace_partition("scaling_minute_scored", d, scored)
            logger.info("OOF scored scaling_minute_scored %s (%d rows)", d, len(scored))
            del day_df, scored
            gc.collect()
    else:
        logger.warning("Insufficient scaling samples; skipping scaling training.")


def run_training_pipeline() -> None:
    settings = get_settings()
    repo = get_repository(settings)
    if isinstance(repo, BigQueryRepository):
        _run_bigquery_partitioned(repo)
        return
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
