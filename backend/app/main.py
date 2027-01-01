"""FastAPI entrypoint for League Meta Lab."""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware

from app.api.auth import router as auth_router
from app.api.routes import _get_pair_bundle, filters_metadata, meta_overview
from app.api.routes import router as analytics_router
from app.config import get_settings
from app.ddragon import ddragon
from app.storage.repository import get_repository

logger = logging.getLogger(__name__)


def _warm_caches() -> None:
    try:
        filters_metadata()
        meta_overview(start_date=None, end_date=None, tier="ALL", region="ALL", role="ALL")
        _get_pair_bundle(get_repository(), None, None, "ALL", "ALL")
        logger.info("Startup cache warmup complete")
    except (RuntimeError, ValueError, OSError) as exc:
        logger.warning("Startup cache warmup skipped: %s", exc)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await ddragon.refresh()
    if get_settings().storage_backend.lower() == "bigquery":
        threading.Thread(target=_warm_caches, daemon=True).start()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="League Meta Lab API",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "storage": settings.storage_backend}

    app.include_router(auth_router)
    app.include_router(analytics_router)
    return app


app = create_app()
