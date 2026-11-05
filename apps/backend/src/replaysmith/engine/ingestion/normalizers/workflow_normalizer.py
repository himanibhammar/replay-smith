"""Workflow-level normalization engine."""

from typing import List, Optional
from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.metadata import WorkflowMetadata, WorkflowSourceType
from replaysmith.engine.ingestion.models.workflow import (
    CURRENT_WORKFLOW_SCHEMA_VERSION,
    NormalizedWorkflow,
)
from replaysmith.engine.ingestion.normalizers.request_normalizer import RequestNormalizer
from replaysmith.engine.ingestion.normalizers.response_normalizer import ResponseNormalizer


class WorkflowNormalizer:
    """Coordinates deep normalization across an entire workflow interaction sequence."""

    @classmethod
    def normalize_workflow(
        cls,
        workflow_id: str,
        interactions: List[NormalizedInteraction],
        source_type: WorkflowSourceType = WorkflowSourceType.HAR_UPLOAD,
        metadata: Optional[WorkflowMetadata] = None,
        target_origin: Optional[str] = None,
        name: Optional[str] = None,
    ) -> NormalizedWorkflow:
        """Transform raw interaction list into a validated, normalized workflow container."""
        warnings: List[str] = []
        normalized_interactions: List[NormalizedInteraction] = []

        start_time = None
        end_time = None

        for idx, inter in enumerate(interactions):
            # Enforce 0-indexed sequence continuity
            normalized_req = RequestNormalizer.normalize(inter.request, warnings)
            normalized_req = normalized_req.model_copy(update={"sequence_index": idx})

            normalized_res = ResponseNormalizer.normalize(inter.response, warnings, idx)

            normalized_inter = inter.model_copy(
                update={
                    "sequence_index": idx,
                    "request": normalized_req,
                    "response": normalized_res,
                }
            )
            normalized_interactions.append(normalized_inter)

            # Track time bounds
            ts = normalized_req.timestamp
            if start_time is None or ts < start_time:
                start_time = ts
            if end_time is None or ts > end_time:
                end_time = ts

        # Infer target origin if not explicitly provided
        if target_origin is None and normalized_interactions:
            origin_counts: dict[str, int] = {}
            for inter in normalized_interactions:
                req = inter.request
                origin = f"{req.url_scheme}://{req.host}"
                if req.port:
                    origin = f"{origin}:{req.port}"
                origin_counts[origin] = origin_counts.get(origin, 0) + 1
            target_origin = max(origin_counts.items(), key=lambda kv: kv[1])[0]

        return NormalizedWorkflow(
            workflow_id=workflow_id,
            name=name,
            schema_version=CURRENT_WORKFLOW_SCHEMA_VERSION,
            source_type=source_type,
            source_metadata=metadata or WorkflowMetadata(),
            target_origin=target_origin,
            capture_start_timestamp=start_time,
            capture_end_timestamp=end_time,
            interactions=normalized_interactions,
            request_count=len(normalized_interactions),
            warnings=warnings,
        )
