"""Run ReplaySmith's analysis stages (ReplayDD, Necessity Map, synthesis, localization) on a bug that
lives in a workspace copy of DemoShop. Every stage is wrapped: a failure is recorded as a finding,
never retried or tuned around.
"""
from __future__ import annotations

import time
import traceback
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

import httpx

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.validation.replay_check import ORIGIN, WorkspaceProcessEnvironment, ingest_har, replay_once


async def _stage(name: str, fn: Callable[[], Awaitable[dict]], out: dict) -> Any:
    t0 = time.monotonic()
    try:
        res = await fn()
        out[name] = {"status": "OK", "seconds": round(time.monotonic() - t0, 1), **res}
        return res
    except Exception as exc:  # recorded as a research finding
        out[name] = {"status": "ERROR", "seconds": round(time.monotonic() - t0, 1),
                     "error": f"{type(exc).__name__}: {str(exc)[:400]}", "trace": traceback.format_exc()[-900:]}
        return None


async def run_pipeline(har: Path, buggy_ws: Path, fixed_ws: Path, work: Path, localization_scenarios: Optional[dict] = None,
                       known_defect: Optional[dict] = None, buggy_bug_mode: bool = False) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    out: dict = {}
    store = WorkflowArtifactStore(base_dir=work / "store")
    _, template = await ingest_har(har, work / "store", "pipeline-har")
    wf_id = template.workflow_id
    ints = template.interactions
    out["interactions"] = [f"i{i}: {x.request.method} {x.request.path}" for i, x in enumerate(ints)]

    # --- reproduction fingerprint (target hash for the stages below)
    rep = await replay_once(store, template, buggy_ws, buggy_bug_mode, "pipe-repro")
    out["reproduction"] = rep.__dict__
    if not rep.reproduced:
        out["abort"] = "bug did not reproduce; stages skipped"
        return out
    target_hash, fail_idx = rep.structural_hash, rep.failing_step
    target_iid = ints[fail_idx].interaction_id

    # --- ReplayDD
    from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
    from replaysmith.engine.minimization.services.minimization_service import MinimizationService

    minimized: list[str] = []

    async def replaydd():
        nonlocal minimized
        env = WorkspaceProcessEnvironment(buggy_ws, 8001, force_bug_mode=buggy_bug_mode)
        await env.start(bug_mode=buggy_bug_mode)
        try:
            assert await env.wait_ready(40)
            cfg = MinimizationConfiguration(
                minimization_id="min-validation", workflow_id=wf_id, authorized_target_origin=ORIGIN,
                target_failure_hash=target_hash, target_interaction_id=target_iid, algorithm="replaydd",
                initial_partitions=2, max_evaluations=40, max_duration_seconds=240.0, candidate_timeout_seconds=20.0,
                dependency_grouping_enabled=True, probability_ranking_enabled=True, verify_1_minimality=True,
                secret_bindings={"password": "AlicePassword123!"})
            r = await MinimizationService(artifact_store=store).run_minimization(config=cfg, environment=env, persist_report=False)
        finally:
            await env.stop()
        minimized = list(r.minimized_interaction_ids)
        idx = {x.interaction_id: i for i, x in enumerate(ints)}
        return {"original": r.original_interaction_count, "minimized": r.minimized_interaction_count,
                "kept": [f"i{idx[m]}" for m in minimized if m in idx], "is_1_minimal": r.is_1_minimal,
                "evaluations": r.total_evaluations, "oracle_executions": r.oracle_executions,
                "target_failures": r.target_failures_observed, "different_failures": r.different_failures_observed,
                "invalid_avoided": r.invalid_candidates_avoided, "duration_s": round(r.total_duration_seconds, 1)}
    await _stage("replaydd", replaydd, out)

    # --- Necessity Map (default config; no hand-written state injections or mutations)
    from replaysmith.engine.necessity.models.report import NecessityAnalysisConfiguration
    from replaysmith.engine.necessity.services.necessity_service import NecessityService

    async def necessity():
        env = WorkspaceProcessEnvironment(buggy_ws, 8001, force_bug_mode=buggy_bug_mode)
        await env.start(bug_mode=buggy_bug_mode)
        try:
            assert await env.wait_ready(40)
            cfg = NecessityAnalysisConfiguration(
                enable_deletion=True, enable_substitution=False, enable_state_injection=False,
                enable_trigger_isolation=True, enable_symptom_isolation=True,
                secret_bindings={"password": "AlicePassword123!"}, execution_timeout_seconds=30.0)
            r = await NecessityService(artifact_store=store).run_analysis(
                workflow_id=wf_id, target_failure_hash=target_hash, config=cfg, environment=env,
                authorized_target_origin=ORIGIN, persist_report=False)
        finally:
            await env.stop()
        roles = {f"i{[x.interaction_id for x in ints].index(c.interaction_id)}": c.primary_role.value for c in r.classifications}
        return {"roles": roles, "distribution": dict(r.role_distribution), "experiments": r.total_experiments}
    await _stage("necessity", necessity, out)

    # --- Regression synthesis with dual (buggy/fixed) verification, N=5
    from replaysmith.engine.synthesis.models.synthesis_report import SynthesisConfiguration
    from replaysmith.engine.synthesis.services.synthesis_service import SynthesisService

    async def synthesis():
        buggy_env = WorkspaceProcessEnvironment(buggy_ws, 8031, force_bug_mode=buggy_bug_mode)
        fixed_env = WorkspaceProcessEnvironment(fixed_ws, 8032, force_bug_mode=False)
        try:
            cfg = SynthesisConfiguration(test_framework="pytest", output_async=True, include_traceability_comments=True,
                                         enable_verification=True, verification_repetitions=5)
            r = await SynthesisService(artifact_store=store).synthesize_regression_test(
                workflow_id=wf_id, target_failure_hash=target_hash, config=cfg,
                candidate_interaction_ids=minimized or None, authorized_target_origin="http://127.0.0.1:8031",
                buggy_environment=buggy_env, fixed_environment=fixed_env, persist_report=True)
        finally:
            await buggy_env.stop()
            await fixed_env.stop()
        (work / "synthesized_test.py").write_text(r.generated_code, encoding="utf-8")
        v = r.verification
        return {"steps": len(r.test_case.steps), "verification": v.outcome.value if v else None,
                "discriminating": getattr(v, "is_discriminating", None), "flakiness": getattr(v, "flakiness_score", None),
                "buggy_runs_failed": sum(1 for x in (v.buggy_runs if v else []) if not x.passed),
                "fixed_runs_passed": sum(1 for x in (v.fixed_runs if v else []) if x.passed),
                "quality": r.quality_metrics.overall_quality, "quality_reasons": list(r.quality_metrics.quality_reasons),
                "test_file": str(work / "synthesized_test.py")}
    await _stage("synthesis", synthesis, out)

    # --- Fault localization (coverage spectra on the buggy workspace)
    if localization_scenarios:
        async def localization():
            return await _localize(buggy_ws, localization_scenarios, known_defect or {}, store)
        await _stage("localization", localization, out)
    return out


async def _localize(buggy_ws: Path, scen: dict, known_defect: dict, store) -> dict:
    from replaysmith.engine.localization.collector.coverage_collector import CoverageCollector
    from replaysmith.engine.localization.collector.execution_adapter import TargetCoverageAdapter
    from replaysmith.engine.localization.models import LocalizationConfiguration, TestExecutionCoverage, TestExecutionOutcome
    from replaysmith.engine.localization.service.localization_service import FaultLocalizationService

    port = 8041
    env = WorkspaceProcessEnvironment(buggy_ws, port, force_bug_mode=False)
    base = await env.start(bug_mode=False)
    collector = CoverageCollector()
    adapter = TargetCoverageAdapter(base_url=base, collector=collector)
    executions: list = []
    try:
        assert await env.wait_ready(40)
        st = adapter.check_status()
        assert st.get("data", {}).get("available") is True or st.get("available") is True, f"coverage unavailable: {st}"
        for kind in ("failing", "passing"):
            for name, fn in scen[kind].items():
                await env.reset_state()
                sid = f"sess_{name}"
                adapter.start_coverage(session_id=sid)
                async with httpx.AsyncClient(base_url=base, timeout=15.0) as c:
                    failed = await fn(c)       # returns True when the failure symptom was observed
                raw = adapter.stop_coverage(session_id=sid).get("data", {})
                outcome = TestExecutionOutcome.FAILED if failed else TestExecutionOutcome.PASSED
                if (kind == "failing") != failed:
                    raise AssertionError(f"scenario {name} expected {kind} but observed failed={failed}")
                executions.append(collector.build_test_execution_coverage(
                    execution_id=f"exec_{name}", test_name=name, outcome=outcome, raw_coverage_data=raw,
                    test_type="synthesized_regression" if kind == "failing" else "regression", source_revision="demo-shop-seeded",
                    application_variant="buggy", environment_id=f"local-{port}", exit_code=1 if failed else 0))
    finally:
        await env.stop()
    svc = FaultLocalizationService(artifact_store=store, source_roots=[buggy_ws / "src"])
    cfg = LocalizationConfiguration(include_source_context=True, context_window_size=5, max_rankings=30, min_ochiai_threshold=0.0,
                                    source_root_filter="demo_shop/services/", strict_single_revision=True)
    rep = svc.analyze_executions(executions=executions, configuration=cfg, workflow_id="wf_validation", known_defect_info=known_defect)
    te = rep.tie_aware_evaluation or {}
    top = rep.top_1_location
    ds = rep.discrimination_summary
    return {"failing": len(scen["failing"]), "passing": len(scen["passing"]),
            "spectrum_adequacy": rep.evidence_summary.spectrum_adequacy.value, "quality": rep.evidence_summary.quality_grade.value,
            "top1": f"{top.file_path}:{top.line_number}" if top is not None and hasattr(top, "line_number") else str(top),
            "discrimination": ds.grade.value if ds else None, "top_tie_group": ds.highest_scoring_tie_group_size if ds else None,
            "defect_distinguishable": ds.is_defect_distinguishable if ds else None, "tie_aware": {k: te[k] for k in list(te)[:12]}}
