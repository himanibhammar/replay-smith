"""Prompt 26 Task 2: diagnostic manifests must only be written under <workflows>/repair/diagnostic_experiments."""

import json
from pathlib import Path
from typing import Any

import pytest

from apps.backend.tests.test_diagnostic_evaluator_v2 import _make_v22_gold_payload
from apps.backend.tests.test_prospective_v22_pipeline import _FakeOfflineLLMClient
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.diagnostic import DiagnosticV22Runner, load_frozen_prompt20_context
from replaysmith.engine.repair.diagnostic.protocol_v22 import build_v22_protocol_prompts

REPO_ROOT = Path(__file__).resolve().parents[3]
MODEL = "qwen2.5-coder:7b-instruct"


async def _run_one(runner: DiagnosticV22Runner) -> Any:
    frozen = runner.frozen_context
    client = _FakeOfflineLLMClient(MODEL, [json.dumps(_make_v22_gold_payload())])
    return await runner.run_single_episode(
        suite_id="s",
        execution_order=1,
        attempt_number=1,
        random_seed=1,
        model_identifier=MODEL,
        prompt_payload=build_v22_protocol_prompts(frozen),
        generation_params={},
        client=client,
    )


async def test_p26_runner_writes_only_under_workflows_repair_diagnostic_experiments(tmp_path: Path):
    storage = tmp_path / "storage"
    store = WorkflowArtifactStore(base_dir=storage / "workflows")
    runner = DiagnosticV22Runner(
        artifact_store=store, repo_root=REPO_ROOT, frozen_context=load_frozen_prompt20_context(REPO_ROOT)
    )
    man = await _run_one(runner)

    intended = storage / "workflows" / "repair" / "diagnostic_experiments"
    assert (intended / f"{man.experiment_id}.json").is_file()
    # The historical bug: files landed in storage/repair/diagnostic_experiments
    assert not (storage / "repair").exists()
    # Nothing else was written anywhere else under tmp_path
    written = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()}
    assert written == {f"storage/workflows/repair/diagnostic_experiments/{man.experiment_id}.json"}


async def test_p26_runner_rejects_write_outside_intended_dir(tmp_path: Path):
    class _EscapingStore(WorkflowArtifactStore):
        def save_diagnostic_experiment_manifest(self, manifest):  # simulates a misrouted store
            stray = tmp_path / "storage" / "repair" / "diagnostic_experiments"
            stray.mkdir(parents=True)
            p = stray / f"{manifest.experiment_id}.json"
            p.write_text("{}", encoding="utf-8")
            return p

    runner = DiagnosticV22Runner(
        artifact_store=_EscapingStore(base_dir=tmp_path / "storage" / "workflows"),
        repo_root=REPO_ROOT,
        frozen_context=load_frozen_prompt20_context(REPO_ROOT),
    )
    with pytest.raises(RuntimeError, match="outside intended directory"):
        await _run_one(runner)


def test_p26_from_settings_anchors_relative_dir_to_repo_root(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a different CWD must not change where artifacts go
    store = WorkflowArtifactStore.from_settings(REPO_ROOT)
    assert store.diagnostic_experiments_dir == (
        REPO_ROOT / "storage" / "workflows" / "repair" / "diagnostic_experiments"
    ).resolve()


def test_p26_no_hardcoded_legacy_path_in_source():
    src = REPO_ROOT / "apps" / "backend" / "src"
    for f in src.rglob("*.py"):
        assert "storage/repair/diagnostic_experiments" not in f.read_text(encoding="utf-8"), f
