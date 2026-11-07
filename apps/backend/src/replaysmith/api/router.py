"""Aggregated versioned API router."""

from fastapi import APIRouter
from replaysmith.api.routes.health import router as health_router
from replaysmith.api.routes.localization import router as localization_router
from replaysmith.api.routes.minimizations import router as minimizations_router
from replaysmith.api.routes.necessity import router as necessity_router
from replaysmith.api.routes.replays import router as replays_router
from replaysmith.api.routes.repairs import router as repairs_router
from replaysmith.api.routes.synthesis import router as synthesis_router
from replaysmith.api.routes.workflows import router as workflows_router

api_v1_router = APIRouter(prefix="/api/v1")

# Mount route groups under version 1
api_v1_router.include_router(health_router)
api_v1_router.include_router(workflows_router)
api_v1_router.include_router(replays_router)
api_v1_router.include_router(minimizations_router)
api_v1_router.include_router(necessity_router)
api_v1_router.include_router(synthesis_router)
api_v1_router.include_router(localization_router)
api_v1_router.include_router(repairs_router)
