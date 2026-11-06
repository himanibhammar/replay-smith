"""Unit tests for replay domain models, configuration validation, and policies."""

import pytest
from replaysmith.engine.replay.models.configuration import (
    ExecutionMode,
    RedirectPolicy,
    ReplayConfiguration,
    RetryPolicy,
    StateResetStrategyType,
)
from replaysmith.engine.replay.models.execution import ExecutionStatus, ReplayExecution
from replaysmith.engine.replay.models.failure_signature import (
    FailureCategory,
    FailureSignature,
    ResponseFingerprint,
)
from replaysmith.engine.replay.models.interaction_result import InteractionStatus, ReplayInteractionResult
from replaysmith.engine.replay.models.report import ReplayReport


def test_replay_configuration_validation_success():
    config = ReplayConfiguration(
        workflow_id="wf_test_123",
        authorized_target_origin="http://localhost:8001/",
        execution_mode=ExecutionMode.LOCAL_PROCESS,
        request_timeout_seconds=15.0,
        redirect_policy=RedirectPolicy.FOLLOW_SAME_ORIGIN,
        state_reset_strategy=StateResetStrategyType.ADMIN_ENDPOINT,
    )
    # Origin normalized without trailing slash
    assert config.authorized_target_origin == "http://localhost:8001"
    assert config.execution_mode == ExecutionMode.LOCAL_PROCESS
    assert config.request_timeout_seconds == 15.0


def test_replay_configuration_invalid_origins():
    # Missing scheme
    with pytest.raises(ValueError, match="scheme must be 'http' or 'https'"):
        ReplayConfiguration(
            workflow_id="wf_1",
            authorized_target_origin="localhost:8001",
        )

    # Disallowed scheme
    with pytest.raises(ValueError, match="scheme must be 'http' or 'https'"):
        ReplayConfiguration(
            workflow_id="wf_1",
            authorized_target_origin="ftp://example.com",
        )

    # Origin with path gets normalized to scheme://netloc
    config = ReplayConfiguration(
        workflow_id="wf_1",
        authorized_target_origin="http://localhost:8001/api/v1",
    )
    assert config.authorized_target_origin == "http://localhost:8001"


def test_replay_report_serialization():
    execution = ReplayExecution(
        replay_id="rep_999",
        workflow_id="wf_123",
        status=ExecutionStatus.COMPLETED,
        interactions_attempted=5,
        interactions_successful=5,
    )
    result = ReplayInteractionResult(
        interaction_id="inter_1",
        sequence_index=0,
        status=InteractionStatus.SUCCESS,
        actual_method="GET",
        actual_url="http://localhost:8001/health",
        actual_status_code=200,
    )
    report = ReplayReport(
        replay_id="rep_999",
        workflow_id="wf_123",
        execution=execution,
        interaction_results=[result],
        reproduction_assessment="NOT_REPRODUCED",
    )

    dumped = report.model_dump(mode="json")
    assert dumped["replay_id"] == "rep_999"
    assert dumped["schema_version"] == "1.0"
    assert len(dumped["interaction_results"]) == 1
    assert dumped["execution"]["status"] == "COMPLETED"
