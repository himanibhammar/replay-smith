import asyncio
from pathlib import Path

from replaysmith.engine.synthesis.verification.test_runner import TestRunner


def test_runner_pins_rootdir_and_confcutdir_to_test_folder(tmp_path):
    t = tmp_path / "sub" / "t_ok.py"
    t.parent.mkdir()
    t.write_text("def test_x():\n    assert True\n", encoding="utf-8")
    r = asyncio.run(TestRunner().run_test(t, "http://127.0.0.1:9", "fixed"))
    cmd = r.environment_info["command"]
    assert r.passed and r.exit_code == 0
    assert f"--rootdir {t.parent.resolve()}" in cmd and f"--confcutdir {t.parent.resolve()}" in cmd


def test_runner_reports_real_assertion_failure_as_failure(tmp_path):
    t = tmp_path / "t_bad.py"
    t.write_text("def test_x():\n    assert 1 == 2\n", encoding="utf-8")
    r = asyncio.run(TestRunner().run_test(t, "http://127.0.0.1:9", "buggy"))
    assert not r.passed and r.exit_code == 1
