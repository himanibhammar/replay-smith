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
    i0: Login                      -> SETUP (Bearer token prerequisite)
    i1: GET /products              -> NOISE (Browsing query)
    i2: POST /cart                 -> NOISE (Redundant cart creation)
    i3: POST /cart/items Keyboard  -> SETUP (Threshold prerequisite)
    i4: POST /cart/items Desk Mat  -> SETUP (Subtotal prerequisite)
    i5: GET /cart                  -> NOISE (Inspection query)
    i6: POST /coupons/validate     -> NOISE (Preview validation)
    i7: POST /cart/apply-coupon    -> TRIGGER (Activates flawed 200% discount)
    i8: POST /checkout             -> SYMPTOM (Invoice failure observation site)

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
    print("\n" + "=" * 80)
    print("REPLAYSMITH EMPIRICAL EVALUATION: NECESSITY MAP (DEMOSHOP BUG-001)")
    print("=" * 80)
    print(f"{'Interaction':<30} | {'Method & Endpoint':<25} | {'9-Step Role':<10} | {'5-Step Role':<10}")
    print("-" * 80)

    role_9_map = {c.interaction_id: c.primary_role.value for c in report_9.classifications}
    role_5_map = {c.interaction_id: c.primary_role.value for c in report_5.classifications}

    for idx, inter in enumerate(template.interactions):
        iid = inter.interaction_id
        desc = f"i{idx}: {inter.request.method} {inter.request.path}"
        r9 = role_9_map.get(iid, "-")
        r5 = role_5_map.get(iid, "-")
        print(f"{f'i{idx} ({iid[:8]})':<30} | {f'{inter.request.method} {inter.request.path}':<25} | {r9:<10} | {r5:<10}")

    print("=" * 80)
    print(f"9-Step Distribution:  {report_9.role_distribution}")
    print(f"5-Step Distribution:  {report_5.role_distribution}")
    print(f"9-Step Experiments:   {report_9.total_experiments} in {report_9.execution_time_seconds:.2f}s")
    print(f"5-Step Experiments:   {report_5.total_experiments} in {report_5.execution_time_seconds:.2f}s")
    print("=" * 80)

    # 6. Verify 9-Step Classifications
    assert role_9_map[int_ids[0]] == InteractionRole.SETUP.value
    assert role_9_map[int_ids[1]] == InteractionRole.NOISE.value
    assert role_9_map[int_ids[2]] == InteractionRole.NOISE.value
    assert role_9_map[int_ids[3]] == InteractionRole.SETUP.value
    assert role_9_map[int_ids[4]] == InteractionRole.SETUP.value
    assert role_9_map[int_ids[5]] == InteractionRole.NOISE.value
    assert role_9_map[int_ids[6]] == InteractionRole.NOISE.value
    assert role_9_map[int_ids[7]] == InteractionRole.TRIGGER.value
    assert role_9_map[int_ids[8]] == InteractionRole.SYMPTOM.value

    assert report_9.role_distribution["NOISE"] == 4
    assert report_9.role_distribution["SETUP"] == 3
    assert report_9.role_distribution["TRIGGER"] == 1
    assert report_9.role_distribution["SYMPTOM"] == 1
    assert report_9.role_distribution.get("UNCLEAR", 0) == 0

    # 7. Verify 5-Step Minimized Classifications
    assert role_5_map[int_ids[0]] == InteractionRole.SETUP.value
    assert role_5_map[int_ids[3]] == InteractionRole.SETUP.value
    assert role_5_map[int_ids[4]] == InteractionRole.SETUP.value
    assert role_5_map[int_ids[7]] == InteractionRole.TRIGGER.value
    assert role_5_map[int_ids[8]] == InteractionRole.SYMPTOM.value

    assert report_5.role_distribution.get("NOISE", 0) == 0
    assert report_5.role_distribution["SETUP"] == 3
    assert report_5.role_distribution["TRIGGER"] == 1
    assert report_5.role_distribution["SYMPTOM"] == 1
    assert report_5.role_distribution.get("UNCLEAR", 0) == 0

