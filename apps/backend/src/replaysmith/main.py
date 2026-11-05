"""Main FastAPI application factory and ASGI entrypoint for ReplaySmith."""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from replaysmith import __version__
from replaysmith.api.router import api_v1_router
from replaysmith.api.routes.health import router as health_router
from replaysmith.core.config import Settings, get_settings
from replaysmith.core.exceptions import register_exception_handlers
from replaysmith.core.logging import CorrelationIdMiddleware, setup_logging
from replaysmith.db.session import dispose_engine

logger = logging.getLogger("replaysmith.app")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage application startup and graceful shutdown lifecycles."""
    settings: Settings = app.state.settings
    setup_logging(settings.log_level)
    logger.info(
        "Starting %s v%s [Environment: %s, Debug: %s]",
        settings.app_name,
        settings.app_version,
        settings.environment,
        settings.debug,
    )
    yield
    logger.info("Initiating graceful shutdown for %s...", settings.app_name)
    await dispose_engine()
    logger.info("Shutdown complete.")


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    """FastAPI application factory with versioned routing, CORS, and lifecycle management."""
    cfg = settings or get_settings()

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        debug=cfg.debug,
        description=(
            "ReplaySmith Control-Plane API: State-Aware Minimization and "
            "Verified Regression Testing for Failing API Workflows."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.state.settings = cfg

    # 1. Observability Middlewares
    app.add_middleware(CorrelationIdMiddleware)

    # 2. Cross-Origin Resource Sharing (CORS)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Correlation-ID"],
    )

    # 3. Centralized Exception Handlers
    register_exception_handlers(app)

    # 4. Route Registration
    # Root-level health probes (Docker / Kubernetes compatibility)
    app.include_router(health_router)

    # Versioned API Router (/api/v1)
    app.include_router(api_v1_router)

    @app.get("/", tags=["Root"], summary="API Root")
    async def root() -> dict[str, str]:
        return {
            "name": cfg.app_name,
            "version": cfg.app_version,
            "docs": "/docs",
            "health": "/health/live",
            "api_v1": cfg.api_v1_prefix,
        }

    return app


# ASGI instance for direct Uvicorn execution
app = create_app()
