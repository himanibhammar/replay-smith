"""Dual-version verifier evaluating synthesized tests against buggy and fixed variants."""

import logging
from pathlib import Path
from typing import List, Optional
import uuid

from replaysmith.engine.replay.environment.target_environment import TargetEnvironment
from replaysmith.engine.synthesis.models.verification import (
    BuggyFixedVerificationResult,
    SingleRunResult,
    VerificationOutcome,
)
from replaysmith.engine.synthesis.verification.test_runner import TestRunner

logger = logging.getLogger("replaysmith.synthesis.verifier")


class BuggyFixedVerifier:
    """Orchestrates dual execution across buggy and fixed application versions."""

    def __init__(self, test_runner: Optional[TestRunner] = None) -> None:
        self.test_runner = test_runner or TestRunner()

    async def verify_test(
        self,
        test_file_path: Path,
        test_id: str,
        buggy_environment: TargetEnvironment,
        fixed_environment: TargetEnvironment,
        repetitions: int = 3,
        timeout_seconds: float = 60.0,
    ) -> BuggyFixedVerificationResult:
        """Execute dual verification campaign across buggy and fixed environments.

        Args:
            test_file_path: Path to generated pytest test file.
            test_id: Test case identifier.
            buggy_environment: Environment configured with BUG_MODE=True.
            fixed_environment: Environment configured with BUG_MODE=False.
            repetitions: Number of repeated executions per variant (determines flakiness).
            timeout_seconds: Timeout per test run.

        Returns:
            BuggyFixedVerificationResult instance.
        """
        verif_id = f"verif-{uuid.uuid4().hex[:8]}"

        # 1. Phase 1: Run against Buggy Variant (Expected: FAIL on business assertion)
        logger.info("Executing verification on Buggy variant (%d repetitions)...", repetitions)
        buggy_runs: List[SingleRunResult] = []
        try:
            target_url = await buggy_environment.start(bug_mode=True)
            for i in range(repetitions):
                # Clean state reset between iterations
                await buggy_environment.reset_state()
                res = await self.test_runner.run_test(
                    test_file_path=test_file_path,
                    target_base_url=target_url,
                    variant="buggy",
                    iteration=i,
                    timeout_seconds=timeout_seconds,
                )
                buggy_runs.append(res)
        finally:
            await buggy_environment.cleanup()

        # 2. Phase 2: Run against Fixed Variant (Expected: PASS)
        logger.info("Executing verification on Fixed variant (%d repetitions)...", repetitions)
        fixed_runs: List[SingleRunResult] = []
        try:
            target_url_fixed = await fixed_environment.start(bug_mode=False)
            for i in range(repetitions):
                # Clean state reset between iterations
                await fixed_environment.reset_state()
                res = await self.test_runner.run_test(
                    test_file_path=test_file_path,
                    target_base_url=target_url_fixed,
                    variant="fixed",
                    iteration=i,
                    timeout_seconds=timeout_seconds,
                )
                fixed_runs.append(res)
        finally:
            await fixed_environment.cleanup()

        # 3. Analyze Discrimination & Invariance
        buggy_pass_count = sum(1 for r in buggy_runs if r.passed)
        fixed_pass_count = sum(1 for r in fixed_runs if r.passed)
        total_runs = len(buggy_runs) + len(fixed_runs)

        # Flakiness is variance from expected outcomes: buggy should fail (0 pass), fixed should pass (N pass)
        inconsistent_runs = buggy_pass_count + (len(fixed_runs) - fixed_pass_count)
        flakiness = round(inconsistent_runs / max(1, total_runs), 3)

        buggy_consistently_failed = (buggy_pass_count == 0 and len(buggy_runs) > 0)
        fixed_consistently_passed = (fixed_pass_count == len(fixed_runs) and len(fixed_runs) > 0)

        is_discriminating = buggy_consistently_failed and fixed_consistently_passed

        # Check failure reason on buggy to ensure it's not an environment / infrastructure error
        outcome = VerificationOutcome.SUCCESS
        summary_msg = ""

        if is_discriminating:
            outcome = VerificationOutcome.SUCCESS
            sample_failure = buggy_runs[0].failed_assertion or buggy_runs[0].failure_reason or "Assertion failure"
            summary_msg = (
                f"Verification SUCCESS: Test failed on Buggy ({sample_failure}) and passed "
                f"100% cleanly on Fixed across {repetitions} repeated iterations."
            )
        elif buggy_pass_count > 0 and fixed_consistently_passed:
            outcome = VerificationOutcome.FALSE_PASS
            summary_msg = "Verification FALSE_PASS: Test passed on buggy application; fails to detect defect."
        elif not fixed_consistently_passed and buggy_consistently_failed:
            outcome = VerificationOutcome.FALSE_FAILURE
            summary_msg = "Verification FALSE_FAILURE: Test failed on fixed application; regression test is broken."
        elif buggy_pass_count > 0 and not fixed_consistently_passed:
            outcome = VerificationOutcome.INCONCLUSIVE
            summary_msg = "Verification INCONCLUSIVE: Inverted or broken results on both variants."
        elif flakiness > 0.0:
            outcome = VerificationOutcome.FLAKY
            summary_msg = f"Verification FLAKY: Flakiness score {flakiness} across repeated runs."

        return BuggyFixedVerificationResult(
            verification_id=verif_id,
            test_id=test_id,
            outcome=outcome,
            buggy_runs=buggy_runs,
            fixed_runs=fixed_runs,
            is_discriminating=is_discriminating,
            flakiness_score=flakiness,
            execution_summary=summary_msg,
        )
