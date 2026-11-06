"""End-to-end empirical benchmark evaluating Necessity Map on DemoShop BUG-001."""

import logging
from pathlib import Path
import pytest
from demo_shop.services.auth_service import create_access_token

from replaysmith.engine.ingestion.services.ingestion_service import WorkflowIngestionService
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.necessity.models.necessity import InteractionRole
from replaysmith.engine.necessity.models.report import NecessityAnalysisConfiguration
from replaysmith.engine.necessity.services.necessity_service import NecessityService
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
from replaysmith.engine.replay.environment.local_adapter import InProcessEnvironmentAdapter

logger = logging.getLogger("replaysmith.benchmark.necessity")
FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest.mark.asyncio
async def test_demoshop_necessity_map_benchmark(tmp_path: Path):
    """
    Empirical research evaluation of Necessity Map on DemoShop BUG-001 (Coupon Defect).

    9-Interaction Motivating Trace:
    i0: Login                      -> SETUP (CONFIRMED: Bearer token state injection restores H*)
    i1: GET /products              -> NOISE (CONFIRMED: Browsing query, deletion preserves H*)
    i2: POST /cart                 -> NOISE (CONFIRMED: Redundant cart creation, deletion preserves H*)
    i3: POST /cart/items Keyboard  -> SETUP (PROVISIONAL: Threshold prerequisite, no direct state injection)
    i4: POST /cart/items Desk Mat  -> SETUP (PROVISIONAL: Subtotal prerequisite, no direct state injection)
    i5: GET /cart                  -> NOISE (CONFIRMED: Inspection query, deletion preserves H*)
    i6: POST /coupons/validate     -> NOISE (CONFIRMED: Preview validation, deletion preserves H*)
    i7: POST /cart/apply-coupon    -> TRIGGER (CONFIRMED: WELCOME10 prevents H*, FLAT200 restores H*)
    i8: POST /checkout             -> UNCLEAR (INCONCLUSIVE: Defect calculation site + symptom manifestation)

    5-Interaction Minimized Trace:
    [i0, i3, i4, i7, i8]           -> Certified 1-minimal, 0 NOISE!
    """
    store = WorkflowArtifactStore(base_dir=tmp_path / "benchmark_necessity_store")

    # 1. Ingest and normalize HAR trace
    har_path = FIXTURES_DIR / "demoshop_coupon_benchmark.har"
    har_content = har_path.read_text(encoding="utf-8")
    ingest_svc = WorkflowIngestionService(store=store)
    ingest_res = ingest_svc.ingest_har(
        har_content, name="DemoShop Necessity Map Benchmark", persist=True
    )
    assert ingest_res.workflow is not None
    wf_id = ingest_res.workflow_id

    # 2. Analyze value graph and generate workflow template
    analyzer = WorkflowValueAnalyzer(artifact_store=store)
    _, template = analyzer.analyze_by_id(wf_id, persist=True)
    assert len(template.interactions) == 9

    target_hash = "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3"
    auth_token = create_access_token(user_id=1, email="alice@example.com", is_admin=False)

    int_ids = [i.interaction_id for i in template.interactions]
    login_id = int_ids[0]
    coupon_id = int_ids[7]

    # Configure state injection for i0 (auth token) and input mutation for i7 (valid coupon)
    custom_state_injections = {login_id: {"auth_token": auth_token}}
    custom_input_mutations = {
        coupon_id: [{"param": "code", "new_value": "WELCOME10"}]
    }

    env = InProcessEnvironmentAdapter(base_url="http://localhost:8001")
    await env.start(bug_mode=True)
    service = NecessityService(artifact_store=store)

    # 3. Analyze Full 9-Interaction Workflow
    config_9 = NecessityAnalysisConfiguration(
        enable_deletion=True,
        enable_substitution=False,
        enable_state_injection=True,
        enable_trigger_isolation=True,
        enable_symptom_isolation=True,
        secret_bindings={"password": "AlicePassword123!"},
        custom_state_injections=custom_state_injections,
        custom_input_mutations=custom_input_mutations,
        execution_timeout_seconds=30.0,
    )

    logger.info("=== RUNNING FULL 9-INTERACTION NECESSITY MAP ANALYSIS ===")
    report_9 = await service.run_analysis(
        workflow_id=wf_id,
        target_failure_hash=target_hash,
        config=config_9,
        environment=env,
        authorized_target_origin="http://localhost:8001",
        persist_report=True,
    )

    # 4. Analyze Minimized 5-Interaction Workflow [0, 3, 4, 7, 8]
    minimized_ids = [int_ids[0], int_ids[3], int_ids[4], int_ids[7], int_ids[8]]
    config_5 = NecessityAnalysisConfiguration(
        enable_deletion=True,
        enable_substitution=False,
        enable_state_injection=True,
        enable_trigger_isolation=True,
        enable_symptom_isolation=True,
        secret_bindings={"password": "AlicePassword123!"},
        custom_state_injections=custom_state_injections,
        custom_input_mutations=custom_input_mutations,
        execution_timeout_seconds=30.0,
    )

    logger.info("=== RUNNING MINIMIZED 5-INTERACTION NECESSITY MAP ANALYSIS ===")
    report_5 = await service.run_analysis(
        workflow_id=wf_id,
        target_failure_hash=target_hash,
        config=config_5,
        candidate_interaction_ids=minimized_ids,
        environment=env,
        authorized_target_origin="http://localhost:8001",
        persist_report=True,
    )

    # 5. Output Empirical Comparison Table
    print("\n" + "=" * 90)
    print("REPLAYSMITH EMPIRICAL EVALUATION: NECESSITY MAP (DEMOSHOP BUG-001)")
    print("=" * 90)
    print(f"{'Interaction':<30} | {'Method & Endpoint':<25} | {'9-Step Role':<12} | {'5-Step Role':<12}")
    print("-" * 90)

    role_9_map = {c.interaction_id: c.primary_role.value for c in report_9.classifications}
    role_5_map = {c.interaction_id: c.primary_role.value for c in report_5.classifications}
    class_9_map = {c.interaction_id: c for c in report_9.classifications}
    class_5_map = {c.interaction_id: c for c in report_5.classifications}

    for idx, inter in enumerate(template.interactions):
        iid = inter.interaction_id
        desc = f"i{idx}: {inter.request.method} {inter.request.path}"
        r9 = role_9_map.get(iid, "-")
        r5 = role_5_map.get(iid, "-")
        print(f"{f'i{idx} ({iid[:8]})':<30} | {f'{inter.request.method} {inter.request.path}':<25} | {r9:<12} | {r5:<12}")

    print("=" * 90)
    print(f"9-Step Distribution:  {report_9.role_distribution}")
    print(f"5-Step Distribution:  {report_5.role_distribution}")
    print(f"9-Step Experiments:   {report_9.total_experiments} in {report_9.execution_time_seconds:.2f}s")
    print(f"5-Step Experiments:   {report_5.total_experiments} in {report_5.execution_time_seconds:.2f}s")
    print("=" * 90)

    # Print 9-Step Experiment Inventory
    print("\n" + "-" * 95)
    print("9-STEP EXPERIMENT INVENTORY")
    print("-" * 95)
    print(f"{'Exp ID':<18} | {'Type':<24} | {'Target':<14} | {'Reproduced?':<12} | {'Observed Fingerprint':<18} | {'Validity'}")
    print("-" * 95)
    for exp in report_9.experiments:
        repro = str(exp.result.target_failure_reproduced) if exp.result else "N/A"
        fprint = (exp.result.observed_failure_fingerprint[:12] + "...") if exp.result and exp.result.observed_failure_fingerprint else "None"
        val = exp.result.validity.value if exp.result else "N/A"
        print(f"{exp.experiment_id:<18} | {exp.experiment_type.value:<24} | {exp.target_interaction_id[:14]:<14} | {repro:<12} | {fprint:<18} | {val}")
    print("-" * 95)

    # Print 5-Step Experiment Inventory
    print("\n" + "-" * 95)
    print("5-STEP MINIMIZED EXPERIMENT INVENTORY")
    print("-" * 95)
    print(f"{'Exp ID':<18} | {'Type':<24} | {'Target':<14} | {'Reproduced?':<12} | {'Observed Fingerprint':<18} | {'Validity'}")
    print("-" * 95)
    for exp in report_5.experiments:
        repro = str(exp.result.target_failure_reproduced) if exp.result else "N/A"
        fprint = (exp.result.observed_failure_fingerprint[:12] + "...") if exp.result and exp.result.observed_failure_fingerprint else "None"
        val = exp.result.validity.value if exp.result else "N/A"
        print(f"{exp.experiment_id:<18} | {exp.experiment_type.value:<24} | {exp.target_interaction_id[:14]:<14} | {repro:<12} | {fprint:<18} | {val}")
    print("-" * 95)

    # 6. Verify 9-Step Classifications
    assert role_9_map[int_ids[0]] == InteractionRole.SETUP.value
    assert class_9_map[int_ids[0]].classification_status.value == "CONFIRMED"
    assert class_9_map[int_ids[0]].confidence_score >= 0.85

    assert role_9_map[int_ids[1]] == InteractionRole.NOISE.value
    assert role_9_map[int_ids[2]] == InteractionRole.NOISE.value

    assert role_9_map[int_ids[3]] == InteractionRole.SETUP.value
    assert class_9_map[int_ids[3]].classification_status.value == "PROVISIONAL"
    assert class_9_map[int_ids[3]].confidence_score <= 0.65

    assert role_9_map[int_ids[4]] == InteractionRole.SETUP.value
    assert class_9_map[int_ids[4]].classification_status.value == "PROVISIONAL"
    assert class_9_map[int_ids[4]].confidence_score <= 0.65

    assert role_9_map[int_ids[5]] == InteractionRole.NOISE.value
    assert role_9_map[int_ids[6]] == InteractionRole.NOISE.value

    assert role_9_map[int_ids[7]] == InteractionRole.TRIGGER.value
    assert class_9_map[int_ids[7]].classification_status.value == "CONFIRMED"
    assert class_9_map[int_ids[7]].confidence_score >= 0.85

    assert role_9_map[int_ids[8]] == InteractionRole.UNCLEAR.value
    assert InteractionRole.SYMPTOM in class_9_map[int_ids[8]].secondary_roles
    assert class_9_map[int_ids[8]].classification_status.value == "INCONCLUSIVE"
    assert class_9_map[int_ids[8]].confidence_score <= 0.45

    assert report_9.total_experiments == 13
    assert report_9.role_distribution["NOISE"] == 4
    assert report_9.role_distribution["SETUP"] == 3
    assert report_9.role_distribution["TRIGGER"] == 1
    assert report_9.role_distribution.get("SYMPTOM", 0) == 0
    assert report_9.role_distribution["UNCLEAR"] == 1

    # 7. Verify 5-Step Minimized Classifications
    assert role_5_map[int_ids[0]] == InteractionRole.SETUP.value
    assert class_5_map[int_ids[0]].classification_status.value == "CONFIRMED"

    assert role_5_map[int_ids[3]] == InteractionRole.SETUP.value
    assert class_5_map[int_ids[3]].classification_status.value == "PROVISIONAL"

    assert role_5_map[int_ids[4]] == InteractionRole.SETUP.value
    assert class_5_map[int_ids[4]].classification_status.value == "PROVISIONAL"

    assert role_5_map[int_ids[7]] == InteractionRole.TRIGGER.value
    assert class_5_map[int_ids[7]].classification_status.value == "CONFIRMED"

    assert role_5_map[int_ids[8]] == InteractionRole.UNCLEAR.value
    assert InteractionRole.SYMPTOM in class_5_map[int_ids[8]].secondary_roles

    assert report_5.total_experiments == 9
    assert report_5.role_distribution.get("NOISE", 0) == 0
    assert report_5.role_distribution["SETUP"] == 3
    assert report_5.role_distribution["TRIGGER"] == 1
    assert report_5.role_distribution.get("SYMPTOM", 0) == 0
    assert report_5.role_distribution["UNCLEAR"] == 1

