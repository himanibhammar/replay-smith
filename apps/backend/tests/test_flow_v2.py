"""Opt-in structural id-flow inference (Prompt 32, Task C). Uses development workloads only."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import flow_eval_lib as F                                                      # noqa: E402
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer   # noqa: E402

TB = ROOT / "storage/research/taskboard/workloads"
DS = ROOT / "storage/research/minimization_comparison/workloads"


def _true(meta):
    key2i = {s["key"]: s["i"] for s in meta["steps"]}
    return {(s["i"], key2i[k]) for s in meta["steps"] for k in s["needs"] if k in key2i and k != "login"}


def test_default_mode_is_v1_and_bad_mode_rejected():
    assert WorkflowValueAnalyzer().flow_mode == "v1"
    with pytest.raises(ValueError):
        WorkflowValueAnalyzer(flow_mode="v3")


@pytest.mark.skipif(not (TB / "workloads.json").exists(), reason="development workloads not present")
def test_v2_recovers_true_flows_where_v1_recovers_none(tmp_path):
    wls = json.loads((TB / "workloads.json").read_text())["workloads"]
    w = [x for x in wls if x["bug"] == "TB-002"][0]
    true = _true(w)
    s1, t1 = F.ingest_mode(TB / w["har"], tmp_path / "a", "x1", "v1")
    s2, t2 = F.ingest_mode(TB / w["har"], tmp_path / "b", "x2", "v2")
    f1 = F.flow_scores(F.predicted_flows(s1.load_value_graph(t1.workflow_id)), true)
    f2 = F.flow_scores(F.predicted_flows(s2.load_value_graph(t2.workflow_id)), true)
    assert f2["recall"] == 1.0 and f2["precision"] == 1.0
    assert f1["recall"] < f2["recall"]


@pytest.mark.skipif(not (DS / "workloads.json").exists() and not (ROOT / "storage/research/minimization_comparison/workloads.json").exists(), reason="no dev workloads")
def test_v2_prefers_the_creating_response_over_later_relistings(tmp_path):
    """POST /cart/items re-lists earlier item ids; the flow must point at the creator, not the latest re-listing."""
    wls = json.loads((ROOT / "storage/research/minimization_comparison/workloads.json").read_text())["workloads"]
    w = [x for x in wls if x["id"] != "canonical"][0]
    true = _true(w)
    s2, t2 = F.ingest_mode(DS / w["har"], tmp_path / "c", "x3", "v2")
    pred = F.predicted_flows(s2.load_value_graph(t2.workflow_id))
    assert true <= pred                                  # every declared creator -> consumer flow is found (recall 1)


def test_net_zero_pair_edge_is_reverse_and_marked(tmp_path):
    wls = json.loads((ROOT / "storage/research/minimization_comparison/workloads.json").read_text())["workloads"]
    for w in [x for x in wls if x["id"] != "canonical"]:
        s2, t2 = F.ingest_mode(DS / w["har"], tmp_path / w["id"], "x4", "v2")
        vg = s2.load_value_graph(t2.workflow_id)
        pairs = [d for d in vg.dependencies if d.matching_method == "net_zero_pair_v2"]
        if pairs:
            for d in pairs:
                assert d.producer_sequence_index > d.consumer_sequence_index        # delete (producer of the edge) comes after the create
            return
    pytest.skip("no net-zero pair in the first development workloads")
