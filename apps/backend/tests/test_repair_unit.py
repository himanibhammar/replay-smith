"""Unit tests for ReplaySmith Automated Program Repair (APR) engine."""

from datetime import datetime, timezone
import os
from pathlib import Path
import pytest

from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.request import NormalizedRequest, RequestBody
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.context_builder import RepairContextBuilder, redact_sensitive_dict
from replaysmith.engine.repair.diff_validator import DiffValidationError, DiffValidator
from replaysmith.engine.repair.generator import MockPatchGenerator, UnconfiguredPatchGenerator
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    RepairConfiguration,
    RepairOutcome,
    RepairReport,
    RepairRequest,
)


def test_secret_redaction_removes_credentials():
    payload = {
        "user": "alice",
        "password": "SuperSecretPassword123!",
        "token": "secret_jwt_token_here",
        "nested": {
            "api_key": "sk-12345",
            "auth_header": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.token",
        },
        "public_data": 42,
    }
    redacted = redact_sensitive_dict(payload)
    assert redacted["user"] == "alice"
    assert redacted["password"] == "[REDACTED_CREDENTIAL]"
    assert redacted["token"] == "[REDACTED_CREDENTIAL]"
    assert redacted["nested"]["api_key"] == "[REDACTED_CREDENTIAL]"
    assert redacted["nested"]["auth_header"] == "Bearer [REDACTED_TOKEN]"
    assert redacted["public_data"] == 42


def test_diff_validator_accepts_valid_diff():
    diff = (
        "--- a/demo_shop/services/checkout_service.py\n"
        "+++ b/demo_shop/services/checkout_service.py\n"
        "@@ -10,3 +10,3 @@\n"
        "-old_line\n"
        "+new_line\n"
    )
    res = DiffValidator.validate_diff(diff)
    assert res.is_valid
    assert res.files_changed == ["demo_shop/services/checkout_service.py"]
    assert res.lines_added == 1
    assert res.lines_removed == 1


def test_diff_validator_rejects_empty_diff():
    res = DiffValidator.validate_diff("")
    assert not res.is_valid
    assert "empty" in res.rejection_reason.lower()


def test_diff_validator_rejects_absolute_path():
    diff = (
        "--- /etc/passwd\n"
        "+++ /etc/passwd\n"
        "@@ -1,1 +1,1 @@\n"
        "-root\n"
        "+hacked\n"
    )
    with pytest.raises(DiffValidationError) as exc:
        DiffValidator.validate_diff(diff)
    assert "Absolute paths not permitted" in str(exc.value)


def test_diff_validator_rejects_path_traversal():
    diff = (
        "--- a/../../secret.py\n"
        "+++ b/../../secret.py\n"
        "@@ -1,1 +1,1 @@\n"
        "-secret\n"
        "+exposed\n"
    )
    with pytest.raises(DiffValidationError) as exc:
        DiffValidator.validate_diff(diff)
    assert "Path traversal not permitted" in str(exc.value)


def test_diff_validator_rejects_test_modification():
    diff = (
        "--- a/tests/test_something.py\n"
        "+++ b/tests/test_something.py\n"
        "@@ -1,1 +1,1 @@\n"
        "-assert False\n"
        "+assert True\n"
    )
    res = DiffValidator.validate_diff(diff)
    assert not res.is_valid
    assert "prohibited path" in res.rejection_reason.lower()


def test_diff_validator_rejects_synthesized_test_tampering():
    synth_path = "storage/benchmarks/synthesis/test_regression_xyz.py"
    diff = (
        "--- a/test_regression_xyz.py\n"
        "+++ b/test_regression_xyz.py\n"
        "@@ -1,1 +1,1 @@\n"
        "-assert discount <= subtotal\n"
        "+pass\n"
    )
    res = DiffValidator.validate_diff(diff, synthesized_test_path=synth_path)
    assert not res.is_valid
    assert "synthesized regression test" in res.rejection_reason.lower()


def test_unconfigured_generator_flags_missing_provider():
    gen = UnconfiguredPatchGenerator()
    assert not gen.is_configured()


@pytest.mark.asyncio
async def test_mock_patch_generator_produces_candidate(tmp_path):
    store = WorkflowArtifactStore(base_dir=tmp_path)
    gen = MockPatchGenerator()
    assert gen.is_configured()

    req = RepairRequest(
        workflow_id="wf-test-01",
        repair_id="repair-test-01",
    )
    # Create minimal workflow
    wf = NormalizedWorkflow(
        workflow_id="wf-test-01",
        interactions=[
            NormalizedInteraction(
                interaction_id="i-1",
                sequence_index=0,
                request=NormalizedRequest(
                    request_id="r-1",
                    sequence_index=0,
                    method="POST",
                    original_url="http://localhost:8000/checkout",
                    normalized_url="http://localhost:8000/checkout",
                    url_scheme="http",
                    host="localhost",
                    path="/checkout",
                    timestamp=datetime.now(timezone.utc),
                    body=RequestBody(json_payload={"password": "secret"}),
                ),
            )
        ],
    )
    store.save(wf)
    builder = RepairContextBuilder(artifact_store=store)
    ctx = builder.build_context(req)

    candidates = await gen.generate_candidates(ctx, req.repair_config)
    assert len(candidates) >= 1
    assert candidates[0].generation_provider == "mock"
    assert candidates[0].validation_status == CandidateValidationStatus.GENERATED
