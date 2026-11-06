"""API routes for standalone regression test synthesis inspection and report retrieval."""

import logging
from pathlib import Path
from typing import Any, Dict, List
from fastapi import APIRouter, Request, Response, status

from replaysmith.core.config import Settings, get_settings
from replaysmith.core.exceptions import EntityNotFoundError
from replaysmith.core.logging import get_correlation_id
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.synthesis.models.synthesis_report import SynthesisReport
from replaysmith.schemas.common import APIResponse

logger = logging.getLogger("replaysmith.api.synthesis")

router = APIRouter(prefix="/synthesis", tags=["Regression Test Synthesis"])


@router.get(
    "/{synthesis_id}",
    response_model=APIResponse[SynthesisReport],
    status_code=status.HTTP_200_OK,
    summary="Get Regression Test Synthesis Report",
    description="Retrieves a stored regression test synthesis report artifact by synthesis ID.",
)
async def get_synthesis_report(
    request: Request,
    synthesis_id: str,
) -> APIResponse[SynthesisReport]:
    """Retrieve stored synthesis report artifact by ID."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    report = store.load_synthesis_report(synthesis_id)
    if report is None:
        raise EntityNotFoundError(f"Synthesis report '{synthesis_id}' not found.")

    return APIResponse[SynthesisReport](
        status="success",
        message="Synthesis report retrieved successfully.",
        data=report,
        correlation_id=cid,
    )


@router.get(
    "/{synthesis_id}/report",
    response_model=APIResponse[Dict[str, Any]],
    status_code=status.HTTP_200_OK,
    summary="Get Formatted Synthesis Summary",
    description="Retrieves a structured summary of the synthesized regression test, quality metrics, and verification results.",
)
async def get_synthesis_report_summary(
    request: Request,
    synthesis_id: str,
) -> APIResponse[Dict[str, Any]]:
    """Retrieve structured summary of synthesis report."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    report = store.load_synthesis_report(synthesis_id)
    if report is None:
        raise EntityNotFoundError(f"Synthesis report '{synthesis_id}' not found.")

    summary_data = {
        "synthesis_id": report.synthesis_id,
        "workflow_id": report.workflow_id,
        "target_failure_hash": report.target_failure_hash,
        "test_name": report.test_case.name,
        "step_count": len(report.test_case.steps),
        "assertion_count": len(report.test_case.assertions),
        "overall_quality": report.quality_metrics.overall_quality,
        "invariant_coverage_score": report.quality_metrics.invariant_coverage_score,
        "interaction_coverage_ratio": report.quality_metrics.interaction_coverage_ratio,
        "verification_outcome": report.verification.outcome.value if report.verification else None,
        "is_discriminating": report.verification.is_discriminating if report.verification else None,
        "flakiness_score": report.verification.flakiness_score if report.verification else None,
        "generated_file_path": report.generated_file_path,
        "summary_narrative": report.summary_narrative,
        "created_at": report.created_at.isoformat(),
    }

    return APIResponse[Dict[str, Any]](
        status="success",
        message="Synthesis report summary retrieved successfully.",
        data=summary_data,
        correlation_id=cid,
    )


@router.get(
    "/{synthesis_id}/code",
    status_code=status.HTTP_200_OK,
    summary="Get Generated Pytest Code",
    description="Retrieves the generated standalone Python pytest test code directly as text.",
)
async def get_synthesis_code(
    request: Request,
    synthesis_id: str,
) -> Response:
    """Retrieve raw generated pytest test code."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    report = store.load_synthesis_report(synthesis_id)
    if report is None:
        raise EntityNotFoundError(f"Synthesis report '{synthesis_id}' not found.")

    code = report.generated_code
    if not code:
        code = store.load_generated_test_file(report.workflow_id, synthesis_id) or ""

    return Response(content=code, media_type="text/x-python")


@router.get(
    "",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="List Synthesis Reports",
    description="Lists summary descriptors of all stored regression test synthesis reports.",
)
async def list_all_synthesis_reports(
    request: Request,
) -> APIResponse[List[Dict[str, Any]]]:
    """List summary descriptors for all stored synthesis reports."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    summaries = store.list_synthesis_reports()
    return APIResponse[List[Dict[str, Any]]](
        status="success",
        message=f"Retrieved {len(summaries)} synthesis report(s).",
        data=summaries,
        correlation_id=cid,
    )
