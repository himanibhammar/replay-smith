"""Unit tests for counterfactual experiments, executor, runners, and planner."""

from unittest.mock import AsyncMock, MagicMock
import pytest
from replaysmith.engine.ingestion.models.request import HeaderItem, RequestBody
from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.minimization.models.evaluation import CandidateEvaluation, EvaluationOutcome
from replaysmith.engine.necessity.experiments.counterfactual_executor import CounterfactualExecutor
from replaysmith.engine.necessity.experiments.deletion_experiment import DeletionExperimentRunner
from replaysmith.engine.necessity.experiments.experiment_planner import ExperimentPlanner
from replaysmith.engine.necessity.experiments.state_injection_experiment import StateInjectionExperimentRunner
from replaysmith.engine.necessity.experiments.trigger_isolation_experiment import TriggerIsolationExperimentRunner
from replaysmith.engine.necessity.models.experiment import (
    CounterfactualExperiment,
    ExperimentType,
    ExperimentValidity,
)
from replaysmith.engine.necessity.models.report import NecessityAnalysisConfiguration
from replaysmith.engine.rebinding.models.template import (
    TemplatedInteraction,
    TemplatedRequest,
    WorkflowTemplate,
)


@pytest.fixture
def sample_template() -> WorkflowTemplate:
    """Fixture providing a 3-step test workflow template."""
    req0 = TemplatedRequest(
        request_id="req-0",
        sequence_index=0,
        method="POST",
        original_url="http://localhost:8000/api/login",
        templated_url="http://localhost:8000/api/login",
        url_scheme="http",
        host="localhost",
        path="/api/login",
        headers=[HeaderItem(name="Content-Type", value="application/json")],
        body=RequestBody(json_payload={"username": "user", "password": "pwd"}),
    )
    req1 = TemplatedRequest(
        request_id="req-1",
        sequence_index=1,
        method="POST",
        original_url="http://localhost:8000/api/cart/apply-coupon",
        templated_url="http://localhost:8000/api/cart/apply-coupon",
        url_scheme="http",
        host="localhost",
        path="/api/cart/apply-coupon",
        headers=[HeaderItem(name="Content-Type", value="application/json")],
        body=RequestBody(json_payload={"coupon_code": "FLAT200"}),
    )
    req2 = TemplatedRequest(
        request_id="req-2",
        sequence_index=2,
        method="POST",
        original_url="http://localhost:8000/api/checkout",
        templated_url="http://localhost:8000/api/checkout",
        url_scheme="http",
        host="localhost",
        path="/api/checkout",
        headers=[HeaderItem(name="Content-Type", value="application/json")],
    )

    interactions = [
        TemplatedInteraction(interaction_id="int-0", sequence_index=0, request=req0),
        TemplatedInteraction(interaction_id="int-1", sequence_index=1, request=req1),
        TemplatedInteraction(interaction_id="int-2", sequence_index=2, request=req2),
    ]
    return WorkflowTemplate(
        workflow_id="wf-test-1",
        interactions=interactions,
        total_placeholders=0,
    )


def test_executor_apply_mutations(sample_template):
    """Verify input mutations correctly mutate request body and headers."""
    executor = CounterfactualExecutor()
    mutations = [
        {"target_interaction_id": "int-1", "param": "coupon_code", "new_value": "WELCOME10"},
        {"target_interaction_id": "int-2", "headers": {"X-Custom-Header": "123"}},
    ]

    mutated = executor._apply_mutations(sample_template, mutations)
    assert mutated.interactions[1].request.body.json_payload["coupon_code"] == "WELCOME10"
    header_val = next(
        h.value for h in mutated.interactions[2].request.headers if h.name == "X-Custom-Header"
    )
    assert header_val == "123"


def test_executor_apply_state_injection(sample_template):
    """Verify auth token injection attaches Bearer header to all requests."""
    executor = CounterfactualExecutor()
    injected_state = {"auth_token": "token-abc"}

    injected = executor._apply_state_injection(sample_template, injected_state)
    for inter in injected.interactions:
        auth_header = next(
            (h.value for h in inter.request.headers if h.name == "Authorization"), None
        )
        assert auth_header == "Bearer token-abc"


@pytest.mark.asyncio
async def test_executor_execute_experiment(sample_template):
    """Verify CounterfactualExecutor executes via oracle and formats summary."""
    mock_oracle = MagicMock()
    mock_eval = CandidateEvaluation(
        candidate_id="cand-1",
        candidate_hash="hash-1",
        retained_interaction_count=2,
        outcome=EvaluationOutcome.TARGET_FAILURE_PRESERVED,
        matches_target_failure=True,
        observed_failure_hash="target-hash-123",
        duration_ms=45.0,
    )
    mock_oracle.evaluate_candidate = AsyncMock(return_value=mock_eval)

    executor = CounterfactualExecutor(oracle=mock_oracle)
    exp = CounterfactualExperiment(
        experiment_id="exp-1",
        experiment_type=ExperimentType.SINGLE_DELETION,
        target_interaction_id="int-0",
        retained_interaction_ids=["int-1", "int-2"],
    )

    result = await executor.execute_experiment(
        experiment=exp,
        base_template=sample_template,
        target_failure_hash="target-hash-123",
    )

    assert result.experiment_id == "exp-1"
    assert result.target_failure_reproduced is True
    assert result.validity == ExperimentValidity.VALID
    assert result.observed_failure_fingerprint == "target-hash-123"


@pytest.mark.asyncio
async def test_deletion_and_trigger_runners(sample_template):
    """Verify runner helpers invoke executor with appropriate candidate sets."""
    mock_executor = MagicMock()
    mock_executor.execute_experiment = AsyncMock(
        return_value=MagicMock(
            target_failure_reproduced=False,
            validity=ExperimentValidity.VALID,
        )
    )

    del_runner = DeletionExperimentRunner(mock_executor)
    del_exp = await del_runner.run_deletion(
        target_interaction_id="int-1",
        target_interaction_index=1,
        active_interaction_ids=["int-0", "int-1", "int-2"],
        base_template=sample_template,
        target_failure_hash="target-hash-123",
    )
    assert del_exp.experiment_type == ExperimentType.SINGLE_DELETION
    assert del_exp.retained_interaction_ids == ["int-0", "int-2"]

    trig_runner = TriggerIsolationExperimentRunner(mock_executor)
    trig_exp = await trig_runner.run_trigger_isolation(
        target_interaction_id="int-1",
        target_interaction_index=1,
        active_interaction_ids=["int-0", "int-1", "int-2"],
        mutations=[{"param": "coupon_code", "new_value": "WELCOME10"}],
        base_template=sample_template,
        target_failure_hash="target-hash-123",
    )
    assert trig_exp.experiment_type == ExperimentType.TRIGGER_ISOLATION
    assert trig_exp.retained_interaction_ids == ["int-0", "int-1", "int-2"]
    assert len(trig_exp.mutations) == 1


@pytest.mark.asyncio
async def test_experiment_planner_campaign(sample_template):
    """Verify ExperimentPlanner coordinates baseline, deletion, state injection, and trigger isolation."""
    mock_executor = MagicMock()

    # Mock responses: baseline reproduces (True), deletion of int-0 loses failure (False),
    # deletion of int-1 loses failure (False), deletion of int-2 loses failure (False).
    async def mock_exec(experiment, **kwargs):
        if experiment.experiment_type == ExperimentType.BASELINE_REPRODUCTION:
            reproduced = True
        elif experiment.experiment_type == ExperimentType.SINGLE_DELETION:
            reproduced = False
        elif experiment.experiment_type == ExperimentType.STATE_INJECTION:
            reproduced = True  # State injection restores failure!
        elif experiment.experiment_type == ExperimentType.TRIGGER_ISOLATION:
            reproduced = False  # Mutation prevents failure!
        else:
            reproduced = False

        return MagicMock(
            target_failure_reproduced=reproduced,
            validity=ExperimentValidity.VALID,
            observed_failure_fingerprint="target-hash-123" if reproduced else None,
        )

    mock_executor.execute_experiment = AsyncMock(side_effect=mock_exec)

    config = NecessityAnalysisConfiguration(
        custom_state_injections={"int-0": {"auth_token": "token-123"}},
        custom_input_mutations={"int-1": [{"param": "coupon_code", "new_value": "WELCOME10"}]},
        enable_substitution=False,
    )

    planner = ExperimentPlanner(executor=mock_executor, config=config)
    experiments = await planner.plan_and_execute(
        base_template=sample_template,
        target_failure_hash="target-hash-123",
    )

    exp_types = [e.experiment_type for e in experiments]
    assert ExperimentType.BASELINE_REPRODUCTION in exp_types
    assert ExperimentType.SINGLE_DELETION in exp_types
    assert ExperimentType.STATE_INJECTION in exp_types
    assert ExperimentType.TRIGGER_ISOLATION in exp_types
    assert ExperimentType.SYMPTOM_IDENTIFICATION in exp_types

