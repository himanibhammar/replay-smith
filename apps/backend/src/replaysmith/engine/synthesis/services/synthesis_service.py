"""Coordination service orchestrating regression test synthesis, verification, and persistence."""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid

from fastapi import HTTPException, status

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.necessity.models.report import NecessityMapReport
from replaysmith.engine.replay.environment.target_environment import TargetEnvironment
from replaysmith.engine.synthesis.analysis.assertion_planner import AssertionPlanner
from replaysmith.engine.synthesis.generators.pytest_generator import PytestGenerator
from replaysmith.engine.synthesis.models.synthesis_report import (
    SynthesisConfiguration,
    SynthesisQualityMetrics,
    SynthesisReport,
)
from replaysmith.engine.synthesis.models.verification import BuggyFixedVerificationResult
from replaysmith.engine.synthesis.verification.buggy_fixed_verifier import BuggyFixedVerifier
from replaysmith.engine.synthesis.verification.quality_validator import QualityValidator

logger = logging.getLogger("replaysmith.synthesis.service")


class SynthesisService:
    """Coordinates regression test synthesis, verification, and artifact persistence."""

    def __init__(
        self,
        artifact_store: Optional[WorkflowArtifactStore] = None,
        planner: Optional[AssertionPlanner] = None,
        pytest_generator: Optional[PytestGenerator] = None,
        verifier: Optional[BuggyFixedVerifier] = None,
        quality_validator: Optional[QualityValidator] = None,
    ) -> None:
        self.artifact_store = artifact_store or WorkflowArtifactStore()
        self.planner = planner or AssertionPlanner()
        self.pytest_generator = pytest_generator or PytestGenerator()
        self.verifier = verifier or BuggyFixedVerifier()
        self.quality_validator = quality_validator or QualityValidator()

    async def synthesize_regression_test(
        self,
        workflow_id: str,
        target_failure_hash: str,
        config: Optional[SynthesisConfiguration] = None,
        minimization_id: Optional[str] = None,
        necessity_id: Optional[str] = None,
        candidate_interaction_ids: Optional[List[str]] = None,
        authorized_target_origin: str = "http://localhost:8001",
        buggy_environment: Optional[TargetEnvironment] = None,
        fixed_environment: Optional[TargetEnvironment] = None,
        persist_report: bool = True,
    ) -> SynthesisReport:
        """Synthesize, verify, and persist a standalone regression test.

        Args:
            workflow_id: ID of the source workflow.
            target_failure_hash: Structural target failure fingerprint H*.
            config: Optional synthesis configuration.
            minimization_id: Optional ID of ReplayDD minimization artifact.
            necessity_id: Optional ID of Necessity Map artifact.
            candidate_interaction_ids: Optional explicit interaction subset to synthesize.
            authorized_target_origin: Base URL of target application.
            buggy_environment: Optional environment configured with BUG_MODE=True.
            fixed_environment: Optional environment configured with BUG_MODE=False.
            persist_report: Whether to save report and test file to artifact storage.

        Returns:
            SynthesisReport instance.
        """
        cfg = config or SynthesisConfiguration()
        synth_id = f"synth-{uuid.uuid4().hex[:10]}"

        # 1. Validate and load WorkflowTemplate
        template = self.artifact_store.load_workflow_template(workflow_id)
        if not template:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Workflow template for '{workflow_id}' not found. Ingest and rebind workflow first.",
            )

        # 2. Determine active retained interactions
        retained_ids: List[str] = []
        if candidate_interaction_ids:
            retained_ids = list(candidate_interaction_ids)
        elif minimization_id:
            min_report = self.artifact_store.load_minimization_report(minimization_id)
            if not min_report:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Minimization report '{minimization_id}' not found.",
                )
            if min_report.workflow_id != workflow_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Minimization report '{minimization_id}' belongs to workflow '{min_report.workflow_id}', not '{workflow_id}'.",
                )
            retained_ids = list(min_report.minimized_interaction_ids)
        else:
            retained_ids = [i.interaction_id for i in template.interactions]

        # 3. Load Necessity Map report if provided
        necessity_report: Optional[NecessityMapReport] = None
        if necessity_id:
            necessity_report = self.artifact_store.load_necessity_report(necessity_id)
            if not necessity_report:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Necessity report '{necessity_id}' not found.",
                )
            if necessity_report.workflow_id != workflow_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Necessity report '{necessity_id}' belongs to workflow '{necessity_report.workflow_id}', not '{workflow_id}'.",
                )

        # 4. Plan test case and assertions
        test_case = self.planner.plan_test_case(
            template=template,
            target_failure_hash=target_failure_hash,
            retained_interaction_ids=retained_ids,
            necessity_report=necessity_report,
            config=cfg,
        )

        # 5. Generate executable Python pytest code
        generated_code = self.pytest_generator.generate_test_file(
            test_case=test_case,
            target_origin=authorized_target_origin,
        )

        # 6. Save generated test file if persisting
        test_file_path: Optional[Path] = None
        if persist_report:
            test_file_path = self.artifact_store.save_generated_test_file(
                workflow_id=workflow_id,
                synthesis_id=synth_id,
                code=generated_code,
            )

        # 7. Dual Buggy/Fixed Verification (if requested and environments provided)
        verification_result: Optional[BuggyFixedVerificationResult] = None
        if cfg.enable_verification and buggy_environment and fixed_environment and test_file_path:
            logger.info("Executing dual buggy/fixed regression verification for %s...", synth_id)
            verification_result = await self.verifier.verify_test(
                test_file_path=test_file_path,
                test_id=test_case.test_id,
                buggy_environment=buggy_environment,
                fixed_environment=fixed_environment,
                repetitions=cfg.verification_repetitions,
            )

        # 8. Evaluate test quality metrics
        quality_metrics = self.quality_validator.evaluate_quality(
            test_case=test_case,
            generated_code=generated_code,
            verification=verification_result,
        )

        # 9. Build summary narrative
        narrative = self._generate_summary_narrative(
            workflow_id=workflow_id,
            target_failure_hash=target_failure_hash,
            test_case=test_case,
            verification=verification_result,
            quality=quality_metrics,
        )

        report = SynthesisReport(
            synthesis_id=synth_id,
            workflow_id=workflow_id,
            target_failure_hash=target_failure_hash,
            minimization_id=minimization_id,
            necessity_id=necessity_id,
            test_case=test_case,
            generated_code=generated_code,
            generated_file_path=str(test_file_path) if test_file_path else None,
            verification=verification_result,
            quality_metrics=quality_metrics,
            configuration=cfg,
            summary_narrative=narrative,
        )

        if persist_report:
            self.artifact_store.save_synthesis_report(report)

        return report

    def _generate_summary_narrative(
        self,
        workflow_id: str,
        target_failure_hash: str,
        test_case: Any,
        verification: Optional[BuggyFixedVerificationResult],
        quality: SynthesisQualityMetrics,
    ) -> str:
        parts = [
            f"Synthesized regression test '{test_case.name}' for workflow '{workflow_id}' "
            f"under failure fingerprint {target_failure_hash[:12]}... "
            f"Generated {len(test_case.steps)} interaction steps and {len(test_case.assertions)} assertions."
        ]
        if verification:
            parts.append(
                f"Dual verification outcome: {verification.outcome.value} "
                f"(Discriminates Buggy vs. Fixed: {verification.is_discriminating}, "
                f"Flakiness score: {verification.flakiness_score})."
            )
        parts.append(f"Overall test quality grade: {quality.overall_quality}.")
        return " ".join(parts)
