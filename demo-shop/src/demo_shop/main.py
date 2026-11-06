"""DemoShop FastAPI application factory and entrypoint."""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional
from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from demo_shop.api.routes import (
    admin_reset_router,
    auth_router,
    cart_router,
    checkout_router,
    coupons_router,
    orders_router,
    products_router,
)
from demo_shop.config import DemoShopSettings, get_settings
from demo_shop.database import dispose_db

logger = logging.getLogger("demo_shop")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage DemoShop startup and graceful resource cleanup."""
    settings: DemoShopSettings = app.state.settings
    logger.info("DemoShop starting up [Environment: %s, BugMode: %s]", settings.environment, settings.bug_mode)
    if settings.environment in ("testing", "development"):
        from demo_shop.seed import reset_and_seed_database
        try:
            await reset_and_seed_database()
            logger.info("DemoShop initialized database schema and seed data.")
        except Exception as exc:
            logger.error("Failed to auto-seed database on startup: %s", exc)
    yield
    logger.info("DemoShop shutting down...")
    await dispose_db()


def create_app(settings: Optional[DemoShopSettings] = None) -> FastAPI:
    """Instantiate and configure DemoShop FastAPI application."""
    cfg = settings or get_settings()

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description="DemoShop: Reference E-Commerce Benchmark Target for ReplaySmith.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.state.settings = cfg

    # Configure CORS for browser interaction testing
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register API route modules under root and /api/v1
    from fastapi import APIRouter
    v1_router = APIRouter(prefix="/api/v1")
    for r in [
        auth_router,
        products_router,
        cart_router,
        coupons_router,
        checkout_router,
        orders_router,
        admin_reset_router,
    ]:
        v1_router.include_router(r)
        app.include_router(r)
    app.include_router(v1_router)

    @app.get("/health", tags=["Health"], summary="Liveness Probe")
    async def health_check() -> dict:
        return {
            "status": "healthy",
            "app": cfg.app_name,
            "version": cfg.app_version,
            "bug_mode": cfg.bug_mode,
        }

    @app.get("/", tags=["Root"], summary="Storefront Root")
    async def root() -> dict:
        return {
            "name": cfg.app_name,
            "version": cfg.app_version,
            "docs": "/docs",
            "health": "/health",
            "bug_mode": cfg.bug_mode,
        }

    return app


app = create_app()
