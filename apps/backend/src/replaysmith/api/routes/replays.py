"""API routes for standalone replay report inspection."""

import logging
from pathlib import Path
from fastapi import APIRouter, Request, status

from replaysmith.core.config import Settings, get_settings
from replaysmith.core.exceptions import EntityNotFoundError
from replaysmith.core.logging import get_correlation_id
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.replay.models.report import ReplayReport
from replaysmith.schemas.common import APIResponse

logger = logging.getLogger("replaysmith.api.replays")

router = APIRouter(prefix="/replays", tags=["Replays"])


@router.get(
    "/{replay_id}",
    response_model=APIResponse[ReplayReport],
    status_code=status.HTTP_200_OK,
    summary="Get Replay Report",
    description="Retrieves a stored replay report artifact by replay ID.",
)
async def get_replay_report(
    request: Request,
    replay_id: str,
) -> APIResponse[ReplayReport]:
    """Retrieve stored replay execution report by ID."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    report = store.load_replay_report(replay_id)
    if report is None:
        raise EntityNotFoundError(f"Replay report '{replay_id}' not found.")

    return APIResponse[ReplayReport](
        status="success",
        message="Replay report retrieved successfully.",
        data=report,
        correlation_id=cid,
    )
