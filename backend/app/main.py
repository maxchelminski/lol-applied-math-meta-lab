"""FastAPI entrypoint for League Meta Lab."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.routes import router as analytics_router
from app.config import get_settings
from app.ddragon import ddragon


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await ddragon.refresh()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="League Meta Lab API",
        version="1.0.0",
        lifespan=lifespan,
    )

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
