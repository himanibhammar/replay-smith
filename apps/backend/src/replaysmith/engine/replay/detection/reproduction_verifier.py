"""Multi-run controlled failure reproduction verification engine."""

import copy
import logging
import uuid
from typing import TYPE_CHECKING, List, Optional
from pydantic import BaseModel, Field

from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.replay.environment.target_environment import TargetEnvironment
from replaysmith.engine.replay.executor.secret_provider import SecretProvider
from replaysmith.engine.replay.models.configuration import ReplayConfiguration
from replaysmith.engine.replay.models.report import ReplayReport

if TYPE_CHECKING:
    from replaysmith.engine.replay.analysis.replay_orchestrator import ReplayOrchestrator

logger = logging.getLogger("replaysmith.replay.verifier")


class ReproductionVerificationResult(BaseModel):
    """Aggregate result from a multi-run controlled failure reproduction experiment."""

    workflow_id: str = Field(..., description="Target workflow ID evaluated.")
    verification_status: str = Field(
        ...,
        description="Outcome: 'REPRODUCED', 'NOT_REPRODUCED', 'PARTIALLY_REPRODUCED', 'NONDETERMINISTIC', 'INVALID_EXECUTION'.",
    )
    total_buggy_runs: int = Field(default=0, description="Number of buggy-mode executions attempted.")
    successful_buggy_reproductions: int = Field(
        default=0, description="Buggy runs exhibiting identical target failure fingerprint."
    )
    total_fixed_runs: int = Field(default=0, description="Number of clean-mode executions attempted.")
    clean_fixed_runs: int = Field(default=0, description="Clean-mode runs executing with complete success.")
    is_deterministic: bool = Field(default=False, description="True if failure reproduced consistently across all attempts.")
    reproducibility_rate: float = Field(default=0.0, ge=0.0, le=1.0, description="Fraction of buggy runs reproducing failure.")
    buggy_failure_fingerprint: Optional[str] = Field(
        default=None, description="Stable structural hash of observed failure."
    )
    summary: str = Field(default="", description="Human-readable synthesis of reproduction results.")
    buggy_run_reports: List[ReplayReport] = Field(default_factory=list)
    fixed_run_reports: List[ReplayReport] = Field(default_factory=list)


class ReproductionVerifier:
    """Verifies defect reproducibility via repeat runs in buggy and fixed application modes."""

    def __init__(self, orchestrator: "ReplayOrchestrator") -> None:
        self.orchestrator = orchestrator

    async def verify_reproduction(
        self,
        workflow: WorkflowTemplate | NormalizedWorkflow,
        config: ReplayConfiguration,
        environment: Optional[TargetEnvironment] = None,
        secret_provider: Optional[SecretProvider] = None,
        repetitions: int = 3,
    ) -> ReproductionVerificationResult:
        """
        Execute controlled reproduction protocol:
          1. Run N repeat executions against buggy variant (state reset before each run).
          2. Run N repeat executions against fixed variant (state reset before each run).
          3. Compare fingerprints and classify outcome.
        """
        logger.info(
            "Beginning reproduction verification for workflow '%s' (%d buggy runs, %d fixed runs)",
            config.workflow_id,
            repetitions,
            repetitions,
        )

        buggy_reports: List[ReplayReport] = []
        fixed_reports: List[ReplayReport] = []

        # 1. Buggy Mode Repetitions
        for i in range(repetitions):
            run_config = config.model_copy(
                update={"replay_id": f"{config.replay_id}_buggy_{i+1}_{uuid.uuid4().hex[:6]}"}
            )
            report = await self.orchestrator.execute_replay(
                workflow=workflow,
                config=run_config,
                environment=environment,
                secret_provider=secret_provider,
                bug_mode=True,
                persist_report=True,
            )
            buggy_reports.append(report)

        # 2. Fixed Mode Repetitions
        for i in range(repetitions):
            run_config = config.model_copy(
                update={"replay_id": f"{config.replay_id}_fixed_{i+1}_{uuid.uuid4().hex[:6]}"}
            )
            report = await self.orchestrator.execute_replay(
                workflow=workflow,
                config=run_config,
                environment=environment,
                secret_provider=secret_provider,
                bug_mode=False,
                persist_report=True,
            )
            fixed_reports.append(report)

        # 3. Analyze Buggy Failure Fingerprints
        buggy_hashes = []
        target_fingerprint: Optional[str] = None
        for r in buggy_reports:
            if r.observed_failure and r.observed_failure.fingerprint:
                h = r.observed_failure.fingerprint.structural_hash
                buggy_hashes.append(h)
                if not target_fingerprint:
                    target_fingerprint = h

        successful_buggy_reproductions = (
            buggy_hashes.count(target_fingerprint) if target_fingerprint else 0
        )
        reproducibility_rate = (
            successful_buggy_reproductions / repetitions if repetitions > 0 else 0.0
        )

        # 4. Analyze Fixed Mode Outcomes
        clean_fixed_runs = sum(
            1 for r in fixed_reports if r.observed_failure is None and r.execution.status.value == "COMPLETED"
        )

        # 5. Classify Verification Status
        if successful_buggy_reproductions == repetitions and clean_fixed_runs == repetitions:
            verification_status = "REPRODUCED"
            is_deterministic = True
            summary = (
                f"Deterministic failure confirmed: 100% of buggy runs ({repetitions}/{repetitions}) "
                f"reproduced identical failure (hash: {target_fingerprint[:12]}...), and 100% of fixed runs "
                f"({clean_fixed_runs}/{repetitions}) succeeded without errors."
            )
        elif successful_buggy_reproductions > 0 and len(set(buggy_hashes)) > 1:
            verification_status = "NONDETERMINISTIC"
            is_deterministic = False
            summary = f"Failure observed with inconsistent fingerprints across buggy runs: {len(set(buggy_hashes))} distinct signatures."
        elif successful_buggy_reproductions > 0:
            verification_status = "PARTIALLY_REPRODUCED"
            is_deterministic = False
            summary = (
                f"Partial reproduction: {successful_buggy_reproductions}/{repetitions} buggy runs reproduced defect; "
                f"{clean_fixed_runs}/{repetitions} fixed runs succeeded."
            )
        else:
            verification_status = "NOT_REPRODUCED"
            is_deterministic = False
            summary = f"Failure not observed in any of the {repetitions} buggy replay executions."

        return ReproductionVerificationResult(
            workflow_id=config.workflow_id,
            verification_status=verification_status,
            total_buggy_runs=repetitions,
            successful_buggy_reproductions=successful_buggy_reproductions,
            total_fixed_runs=repetitions,
            clean_fixed_runs=clean_fixed_runs,
            is_deterministic=is_deterministic,
            reproducibility_rate=reproducibility_rate,
            buggy_failure_fingerprint=target_fingerprint,
            summary=summary,
            buggy_run_reports=buggy_reports,
            fixed_run_reports=fixed_reports,
        )
