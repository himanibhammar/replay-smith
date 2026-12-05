import re
from pathlib import Path

import pytest

from replaysmith.engine.delivery.ci_status import (FAILURE, NO_CHECKS, PENDING, SUCCESS, TIMEOUT, CIStatusMonitor,
                                                   MockCIClient, classify)

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / "demo-shop" / ".github" / "workflows" / "ci.yml"


def run(name, status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


def test_classify():
    assert classify([]) == NO_CHECKS
    assert classify([run("a"), run("b", conclusion="skipped")]) == SUCCESS
    assert classify([run("a"), run("b", "in_progress", None)]) == PENDING
    assert classify([run("a", conclusion="failure"), run("b", "in_progress", None)]) == FAILURE
    assert classify([run("a", conclusion="timed_out")]) == FAILURE


def test_monitor_polls_until_success_and_sleeps_between():
    slept = []
    c = MockCIClient([[run("t", "queued", None)], [run("t", "in_progress", None)], [run("t")]])
    st = CIStatusMonitor(c, max_polls=5, interval_s=7, sleep=slept.append).wait("abc")
    assert (st.state, st.polls, slept) == (SUCCESS, 3, [7, 7])


def test_monitor_reports_failing_check_names():
    st = CIStatusMonitor(MockCIClient([[run("lint"), run("test", conclusion="failure")]]), sleep=lambda s: None).wait("abc")
    assert st.state == FAILURE and st.failing == ["test"] and st.polls == 1


def test_monitor_times_out_boundedly_without_real_sleep():
    slept = []
    c = MockCIClient([[run("t", "in_progress", None)]])
    st = CIStatusMonitor(c, max_polls=3, interval_s=1, sleep=slept.append).wait("abc")
    assert st.state == TIMEOUT and c.calls == 3 and len(slept) == 2


def test_monitor_rejects_zero_polls():
    with pytest.raises(ValueError):
        CIStatusMonitor(MockCIClient([[]]), max_polls=0)


def test_workflow_template_is_safe():
    t = WORKFLOW.read_text(encoding="utf-8")
    assert "pull_request_target" not in t
    assert re.search(r"^permissions:\s*\n\s+contents: read\s*$", t, re.M)
    assert not re.search(r"contents:\s*write|id-token|pull-requests:\s*write|secrets\.", t)
    assert "persist-credentials: false" in t
    assert re.search(r"^on:\s*\n\s+pull_request:", t, re.M)


def test_workflow_parses_as_yaml_if_available():
    yaml = pytest.importorskip("yaml")
    d = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert d["permissions"] == {"contents": "read"}
    assert "pull_request" in d[True if True in d else "on"]
