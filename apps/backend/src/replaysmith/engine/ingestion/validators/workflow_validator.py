"""Validation engine for normalized workflows."""

from typing import List, Set
from pydantic import BaseModel, Field
from replaysmith.engine.ingestion.models.metadata import ValidationStatus
from replaysmith.engine.ingestion.models.workflow import (
    CURRENT_WORKFLOW_SCHEMA_VERSION,
    NormalizedWorkflow,
)


class ValidationReport(BaseModel):
    """Structured diagnostics identifying fatal errors, recoverable warnings, and informational notices."""

    status: ValidationStatus = ValidationStatus.VALID
    errors: List[str] = Field(default_factory=list, description="Fatal errors preventing replay.")
    warnings: List[str] = Field(default_factory=list, description="Recoverable issues or anomalies.")
    info: List[str] = Field(default_factory=list, description="Informational observations.")

    @property
    def is_valid(self) -> bool:
        """True if workflow has no fatal errors."""
        return len(self.errors) == 0


class WorkflowValidator:
    """Verifies schema compliance, structural integrity, and execution safety of normalized workflows."""

    SUPPORTED_SCHEMA_VERSIONS = {CURRENT_WORKFLOW_SCHEMA_VERSION}

    @classmethod
    def validate(cls, workflow: NormalizedWorkflow) -> ValidationReport:
        """Execute all validation rules over the target workflow."""
        report = ValidationReport()

        # 1. Schema Version Check
        if workflow.schema_version not in cls.SUPPORTED_SCHEMA_VERSIONS:
            report.errors.append(
                f"Unsupported workflow schema version '{workflow.schema_version}'. Supported: {list(cls.SUPPORTED_SCHEMA_VERSIONS)}"
            )

        # 2. Workflow Identifiers & Counts
        if not workflow.workflow_id or not workflow.workflow_id.strip():
            report.errors.append("Workflow is missing a valid 'workflow_id'.")

        if workflow.request_count != len(workflow.interactions):
            report.warnings.append(
                f"Declared request_count ({workflow.request_count}) does not match actual interactions ({len(workflow.interactions)})."
            )

        if len(workflow.interactions) == 0:
            report.warnings.append("Workflow contains zero interactions; cannot be executed.")

        # 3. Interaction & Request Level Validation
        seen_request_ids: Set[str] = set()
        seen_interaction_ids: Set[str] = set()
        prev_timestamp = None

        for idx, interaction in enumerate(workflow.interactions):
            ctx = f"Interaction #{idx}"

            # Interaction ID uniqueness
            if not interaction.interaction_id:
                report.errors.append(f"{ctx} is missing 'interaction_id'.")
            elif interaction.interaction_id in seen_interaction_ids:
                report.errors.append(f"{ctx} has duplicate interaction_id: '{interaction.interaction_id}'.")
            else:
                seen_interaction_ids.add(interaction.interaction_id)

            # Sequence Continuity
            if interaction.sequence_index != idx:
                report.errors.append(
                    f"{ctx} sequence_index mismatch: expected {idx}, got {interaction.sequence_index}."
                )

            # Request checks
            req = interaction.request
            if not req:
                report.errors.append(f"{ctx} is missing the required 'request' object.")
                continue

            if not req.request_id:
                report.errors.append(f"{ctx} request is missing 'request_id'.")
            elif req.request_id in seen_request_ids:
                report.errors.append(f"{ctx} has duplicate request_id: '{req.request_id}'.")
            else:
                seen_request_ids.add(req.request_id)

            # HTTP Method
            if not req.method or not req.method.strip():
                report.errors.append(f"{ctx} has an empty HTTP method.")

            # URL validation
            if not req.normalized_url or not req.normalized_url.strip():
                report.errors.append(f"{ctx} has an empty normalized_url.")
            if not req.host or not req.host.strip():
                report.errors.append(f"{ctx} URL is missing a valid host.")
            if req.url_scheme not in ("http", "https"):
                report.errors.append(f"{ctx} has invalid or unsupported URL scheme: '{req.url_scheme}'.")

            # Timestamp order observation (warning only, not fatal)
            if req.timestamp:
                if prev_timestamp and req.timestamp < prev_timestamp:
                    report.warnings.append(
                        f"{ctx} timestamp ({req.timestamp}) is earlier than preceding interaction ({prev_timestamp})."
                    )
                prev_timestamp = req.timestamp
            else:
                report.warnings.append(f"{ctx} has no timestamp recorded.")

            # Incomplete response observation
            if interaction.response and interaction.response.is_incomplete:
                report.info.append(f"{ctx} response was marked incomplete in capture.")

            # Static asset observation
            if not interaction.is_api_call:
                report.info.append(f"{ctx} was classified as static/media asset ({req.path}).")

        # 4. Synthesize final validation status
        if report.errors:
            report.status = ValidationStatus.INVALID
        elif report.warnings:
            report.status = ValidationStatus.WARNINGS
        else:
            report.status = ValidationStatus.VALID

        return report
