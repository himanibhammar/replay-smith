"""Helpers for Task C: ingest a HAR under a chosen value-flow mode, and score id-flow recall/precision against the generator's declared flows."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
from replaysmith.engine.ingestion.services.ingestion_service import WorkflowIngestionService      # noqa: E402
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore              # noqa: E402
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer     # noqa: E402
from replaysmith.engine.rebinding.models.dependency import DependencyClassification                 # noqa: E402


def ingest_mode(har_path, store_dir, name: str, flow_mode: str = "v1"):
    """Same as validation.replay_check.ingest_har but with an explicit value-flow mode (that module is sealed by the v4 freeze)."""
    store = WorkflowArtifactStore(base_dir=Path(store_dir))
    res = WorkflowIngestionService(store=store).ingest_har(Path(har_path).read_text(encoding="utf-8"), name=name, persist=True)
    _, template = WorkflowValueAnalyzer(artifact_store=store, flow_mode=flow_mode).analyze_by_id(res.workflow_id, persist=True)
    return store, template


def predicted_flows(value_graph) -> set:
    """(consumer index, producer index) of confirmed, non-credential, cross-interaction edges: what the minimizer actually relies on."""
    return {(d.consumer_sequence_index, d.producer_sequence_index) for d in value_graph.dependencies
            if d.is_confirmed and d.classification != DependencyClassification.PROTECTED_CREDENTIAL
            and d.producer_sequence_index != d.consumer_sequence_index and d.matching_method != "net_zero_pair_v2"}


def flow_scores(pred: set, true: set) -> dict:
    tp = len(pred & true)
    return {"true": len(true), "pred": len(pred), "tp": tp, "recall": (tp / len(true)) if true else None, "precision": (tp / len(pred)) if pred else None}


def ingest_both(har_path, store_dir, name: str):
    """One persisted workflow; returns (store, template_v2, value_graph_v1, value_graph_v2).

    The replay template is always built from the v2 flows (an identical ORACLE for every algorithm); the two graphs are what an algorithm may
    *search* with. Interaction ids are shared because both analyses run on the same stored workflow.
    """
    store = WorkflowArtifactStore(base_dir=Path(store_dir))
    res = WorkflowIngestionService(store=store).ingest_har(Path(har_path).read_text(encoding="utf-8"), name=name, persist=True)
    wf = store.load(res.workflow_id)
    vg2, tmpl2 = WorkflowValueAnalyzer(artifact_store=store, flow_mode="v2").analyze_workflow(wf, persist=True)
    vg1, _ = WorkflowValueAnalyzer(artifact_store=store, flow_mode="v1").analyze_workflow(wf, persist=False)
    return store, tmpl2, vg1, vg2
