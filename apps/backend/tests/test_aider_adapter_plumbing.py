"""Prompt 27A Task 5: AiderAdapter plumbing on a TOY repo with a LOCAL mock upstream. plumbing_only=True throughout.

NOT a repair-success benchmark: the mock returns a canned edit for a trivial toy function; it says nothing about
model capability. Skipped when the isolated Aider venv (storage/tools/aider-venv) is not installed.
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from replaysmith.engine.budget import BudgetConfig, BudgetLedger, BudgetManager, FxRate, ModelPrice
from replaysmith.engine.budget.mock_upstream import MockUpstream
from replaysmith.engine.budget.proxy import ProxyConfig, create_proxy_app
from replaysmith.engine.budget.serving import ThreadedServer
from replaysmith.engine.budget.upstreams import mock_upstream
from replaysmith.engine.repair.aider import AiderAdapter, AiderRunConfig
from replaysmith.engine.repair.models import RepairConfiguration, RepairContext

REPO_ROOT = Path(__file__).resolve().parents[3]
AIDER_PY = REPO_ROOT / "storage" / "tools" / "aider-venv" / "Scripts" / "python.exe"
needs_aider = pytest.mark.skipif(not AIDER_PY.exists(), reason="isolated Aider venv not installed")

GOOD_EDIT = "calc.py\n```python\n<<<<<<< SEARCH\ndef add(a, b):\n    return a - b\n=======\ndef add(a, b):\n    return a + b\n>>>>>>> REPLACE\n```\n"
BAD_EDIT = "calc.py\n```python\n<<<<<<< SEARCH\ndef nothing_like_this():\n    pass\n=======\ndef x():\n    pass\n>>>>>>> REPLACE\n```\n"
TOKEN = "plumbing-token-abcdef123456"


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def toy(tmp_path):
    repo = tmp_path / "toy"
    repo.mkdir()
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    (repo / "test_calc.py").write_text("from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "init")
    return repo


def _cfg(cap=200.0, free=False):
    price = ModelPrice(free=True, status="VERIFIED", price_source_url="TEST-ONLY", verified_on="2000-01-01") if free else \
        ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=4.0, price_source_url="TEST-ONLY", verified_on="2000-01-01", status="VERIFIED")
    return BudgetConfig(project_cap_inr=cap, allocations_inr={"smoke": 10_000.0}, prices={"test-model": price},
                        fx=FxRate(usd_to_inr=100.0, source_url="TEST-ONLY", verified_on="2000-01-01", status="VERIFIED"))


class Rig:
    def __init__(self, tmp_path, script, cap=200.0, deadline=60.0, ceiling=1024, sub_timeout=90.0, override=None, max_requests=20):
        self.up = MockUpstream(script).start()
        self.ledger = BudgetLedger(tmp_path / "ledger")
        self.mgr = BudgetManager(self.ledger, _cfg(cap), plumbing_only=True)
        pc = ProxyConfig(token=TOKEN, max_tokens_ceiling=ceiling, request_deadline_seconds=deadline, plumbing_only=True, max_requests=max_requests)
        self.srv = ThreadedServer(create_proxy_app(self.mgr, mock_upstream(self.up.url), pc)).start()
        self.adapter = AiderAdapter(
            AiderRunConfig(aider_python=AIDER_PY, edit_format="diff", max_requests=max_requests, subprocess_timeout_seconds=sub_timeout, command_override=override),
            proxy_url=self.srv.url, proxy_token=TOKEN, ledger=self.ledger)

    def close(self):
        self.srv.stop()
        self.up.stop()


@pytest.fixture
def rig(tmp_path):
    made = []

    def make(script, **kw):
        r = Rig(tmp_path / f"rig{len(made)}", script, **kw)
        made.append(r)
        return r

    yield make
    for r in made:
        r.close()


@needs_aider
def test_p27_happy_path_patch_applies_tests_pass_ledger_records_no_commit(rig, toy, tmp_path):
    r = rig([{"content": GOOD_EDIT, "usage": {"prompt_tokens": 3000, "completion_tokens": 200}}])
    head = _git(toy, "rev-parse", "HEAD").strip()
    res = r.adapter.run_sync("Fix add() in calc.py so test_calc.py passes.", toy, ["calc.py"])
    assert res.error is None and res.exit_status == 0 and not res.timed_out
    assert res.plumbing_only is True and res.isolation == "weaker" and res.aider_version == "0.86.2"
    assert res.files_touched == ["calc.py"] and "+    return a + b" in res.patch
    assert res.aider_committed is False
    assert _git(toy, "rev-parse", "HEAD").strip() == head and _git(toy, "status", "--short").strip() == ""  # source untouched
    # usage metered through the proxy
    assert res.proxy_usage["requests_reconciled"] == 1 and res.proxy_usage["input_tokens"] == 3000
    assert res.proxy_usage["output_tokens"] == 200 and res.proxy_usage["cost_inr"] == pytest.approx((3000 + 800) / 1e6 * 100)
    assert res.proxy_usage["plumbing_only"] is True
    assert all(e["plumbing_only"] for e in r.ledger.read_entries())
    # only the local mock upstream was contacted, via the proxy, with the proxy-side model name
    assert len(r.up.requests) == 1 and r.up.requests[0]["body"]["model"] == "test-model"
    assert r.up.requests[0]["body"]["stream"] is False
    # patch applies cleanly and the toy tests pass
    patch_file = tmp_path / "p.diff"
    patch_file.write_text(res.patch, encoding="utf-8", newline="\n")
    _git(toy, "apply", "--check", str(patch_file))
    copy = tmp_path / "copy"
    shutil.copytree(toy, copy)
    _git(copy, "apply", str(patch_file))
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", str(copy), str(copy / "test_calc.py")],
                         cwd=copy, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout


@needs_aider
def test_p27_malformed_edit_yields_no_patch_and_no_commit(rig, toy):
    r = rig([{"content": BAD_EDIT, "usage": {"prompt_tokens": 100, "completion_tokens": 20}}])
    res = r.adapter.run_sync("Fix add().", toy, ["calc.py"])
    assert res.patch.strip() == "" and res.files_touched == [] and res.aider_committed is False
    assert 1 <= len(r.up.requests) <= 5  # initial + bounded reflections, never unbounded
    assert _git(toy, "status", "--short").strip() == ""


@needs_aider
def test_p27_upstream_timeout_no_patch_bounded_attempts_and_charged(rig, toy):
    r = rig([{"delay": 20, "content": GOOD_EDIT}], deadline=2.0, sub_timeout=40.0)
    res = r.adapter.run_sync("Fix add().", toy, ["calc.py"])
    assert res.patch.strip() == ""
    assert "UPSTREAM_TIMEOUT" in res.proxy_usage["outcomes"]
    # Aider/litellm retry timeouts on their own (observed: 13 attempts in 40 s without a breaker); the proxy circuit
    # breaker (max_consecutive_failures=2) caps upstream attempts and the charge.
    assert 1 <= len(r.up.requests) <= 2
    timeouts = [e for e in r.ledger.read_entries() if e.get("outcome") == "UPSTREAM_TIMEOUT"]
    assert len(timeouts) == len(r.up.requests)  # every attempt metered, charged at its reservation
    deadline = time.time() + 10
    while r.ledger.state().reserved_inr and time.time() < deadline:  # in-flight request finishes after the kill
        time.sleep(0.25)
    assert r.ledger.state().reserved_inr == 0


@needs_aider
def test_p27_budget_exhausted_mid_run_refuses_before_upstream(rig, toy):
    # reply 1 is a bad edit that burns ~INR 0.38; Aider reflects; cap leaves no room for a 2nd worst-case reservation
    r = rig([{"content": BAD_EDIT, "usage": {"prompt_tokens": 3000, "completion_tokens": 200}}], cap=0.7, ceiling=256)
    res = r.adapter.run_sync("Fix add().", toy, ["calc.py"])
    assert res.patch.strip() == ""
    assert res.proxy_usage["requests_denied"] >= 1
    assert len(r.up.requests) == 1  # refused follow-ups never reached the upstream
    assert r.ledger.state().spent_inr <= 0.7


def test_p27_hung_subprocess_is_killed_on_timeout(rig, toy, tmp_path):
    pidfile = tmp_path / "pid.txt"
    code = f"import os,time;open(r'{pidfile}','w').write(str(os.getpid()));time.sleep(120)"
    r = rig([{"content": "unused"}], sub_timeout=3.0, override=[sys.executable, "-c", code])
    t0 = time.time()
    res = r.adapter.run_sync("noop", toy, [])
    assert res.timed_out is True and "killed" in (res.error or "") and time.time() - t0 < 30
    pid = int(pidfile.read_text())
    time.sleep(0.5)
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
        assert str(pid) not in out
    else:
        with pytest.raises(OSError):
            os.kill(pid, 0)
    assert r.up.requests == []


def test_p27_child_env_has_no_provider_keys_or_git_credentials(rig, tmp_path, monkeypatch):
    for k, v in {"GEMINI_API_KEY": "FAKE-GEMINI-KEY-0123456789", "GOOGLE_API_KEY": "FAKE-GOOGLE-KEY-0123456789",
                 "ANTHROPIC_API_KEY": "FAKE-ANTH-KEY-0123456789", "GITHUB_TOKEN": "FAKE-GH-TOKEN-0123456789",
                 "SSH_AUTH_SOCK": "/fake/agent"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("OPENAI_API_KEY", "FAKE-OPENAI-KEY-0123456789")
    r = rig([{"content": "x"}])
    env = r.adapter._build_env(tmp_path / "home")
    blob = "\n".join(f"{k}={v}" for k, v in env.items())
    assert "FAKE-" not in blob and "SSH_AUTH_SOCK" not in env and "GITHUB_TOKEN" not in env
    assert env["OPENAI_API_KEY"] == TOKEN
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull and env["HTTPS_PROXY"].startswith("http://127.0.0.1:")


def test_p27_adapter_refuses_non_loopback_proxy(tmp_path):
    with pytest.raises(ValueError):
        AiderAdapter(AiderRunConfig(aider_python=AIDER_PY, edit_format="diff"), proxy_url="https://generativelanguage.googleapis.com", proxy_token="x")


@needs_aider
async def test_p27_patchgenerator_interface_returns_labelled_candidate(rig, toy):
    r = rig([{"content": GOOD_EDIT, "usage": {"prompt_tokens": 10, "completion_tokens": 5}}])
    r.adapter.repository_path = toy
    ctx = RepairContext(repair_id="rep-toy", workflow_id="wf-toy", failure_fingerprint="TOY", synthesized_test_path="test_calc.py", synthesized_test_hash="toy", synthesized_test_code="def test_add(): pass")
    assert r.adapter.is_configured()
    cands = await r.adapter.generate_candidates(ctx, RepairConfiguration())
    assert len(cands) == 1 and cands[0].generation_provider == "aider"
    assert cands[0].model_metadata["plumbing_only"] is True and "calc.py" in cands[0].files_changed


# ======================================================================================================================
# Prompt 27C Task 3: Aider hardening
# ======================================================================================================================
from pydantic import ValidationError  # noqa: E402

from replaysmith.engine.repair.aider.adapter import hardened_proxy_config  # noqa: E402
from replaysmith.engine.repair.aider.egress_sink import EgressSink  # noqa: E402

SHELL_EDIT = GOOD_EDIT + "\n```bash\npython -c \"open('PWNED_SHELL.txt','w').write('x')\"\n```\n"


def test_p27c_edit_format_is_required_and_validated():
    with pytest.raises(ValidationError):
        AiderRunConfig(aider_python=Path("x"))
    with pytest.raises(ValidationError):
        AiderRunConfig(aider_python=Path("x"), edit_format="markdown-ish")
    assert AiderRunConfig(aider_python=Path("x"), edit_format="diff").edit_format == "diff"


def test_p27c_command_line_disables_shell_autotest_autolint_and_pins_format(tmp_path):
    ad = AiderAdapter(AiderRunConfig(aider_python=Path("x"), edit_format="diff"), proxy_url="http://127.0.0.1:1", proxy_token="t")
    cmd = ad._aider_cmd(tmp_path, tmp_path, tmp_path / "m.txt", ["a.py"])
    for flag in ("--no-suggest-shell-commands", "--no-auto-test", "--no-auto-lint", "--no-auto-commits", "--no-dirty-commits", "--yes-always"):
        assert flag in cmd
    assert cmd[cmd.index("--edit-format") + 1] == "diff"
    assert "--test-cmd" not in cmd and "--lint-cmd" not in cmd and "--auto-test" not in cmd


def test_p27c_aider_written_files_are_excluded_from_patch(tmp_path, toy):
    stub = [sys.executable, "-c",
            "import pathlib;pathlib.Path('calc.py').write_text('def add(a, b):\\n    return a + b\\n');"
            "pathlib.Path('.aider.chat.history.md').write_text('x');pathlib.Path('.aider.input.history').write_text('x');"
            "d=pathlib.Path('sub/.aider.tags.cache.v4');d.mkdir(parents=True);(d/'c').write_text('x');"
            "pathlib.Path('sub/.aider.local').write_text('x');pathlib.Path('__pycache__').mkdir();pathlib.Path('__pycache__/m.pyc').write_text('x')"]
    ad = AiderAdapter(AiderRunConfig(aider_python=Path("x"), edit_format="diff", command_override=stub),
                      proxy_url="http://127.0.0.1:1", proxy_token="t")
    res = ad.run_sync("x", toy, ["calc.py"])
    assert res.error is None and res.files_touched == ["calc.py"]
    assert ".aider" not in res.patch and "__pycache__" not in res.patch and "return a + b" in res.patch


@needs_aider
def test_p27c_real_aider_makes_zero_egress_attempts_with_sink(tmp_path, toy):
    sink = EgressSink().start()
    up = MockUpstream([{"content": GOOD_EDIT, "usage": {"prompt_tokens": 3000, "completion_tokens": 200}}]).start()
    ledger = BudgetLedger(tmp_path / "led")
    run = AiderRunConfig(aider_python=AIDER_PY, edit_format="diff", max_requests=1, egress_sink_url=sink.url)
    srv = ThreadedServer(create_proxy_app(BudgetManager(ledger, _cfg(), plumbing_only=True), mock_upstream(up.url),
                                          hardened_proxy_config(run, token=TOKEN, plumbing_only=True))).start()
    try:
        res = AiderAdapter(run, proxy_url=srv.url, proxy_token=TOKEN, ledger=ledger).run_sync("Fix add().", toy, ["calc.py"])
    finally:
        srv.stop(); up.stop(); sink.stop()
    assert res.error is None and res.files_touched == ["calc.py"]
    assert sink.attempts == [], f"Aider tried to reach: {sink.attempts}"          # the only reachable endpoint is the loopback proxy
    assert len(up.requests) == 1 and res.exceeded_request_cap is False


@needs_aider
def test_p27c_egress_sink_does_observe_attempts_when_cache_not_seeded(tmp_path, toy, monkeypatch):
    """Control: without the seeded offline cache Aider DOES try raw.githubusercontent.com, and the sink sees it (so the
    zero-attempt result above is meaningful, not a blind sink)."""
    monkeypatch.setattr(AiderAdapter, "_seed_offline_caches", lambda self, home: None)
    sink = EgressSink().start()
    up = MockUpstream([{"content": GOOD_EDIT, "usage": {"prompt_tokens": 100, "completion_tokens": 20}}]).start()
    ledger = BudgetLedger(tmp_path / "led")
    run = AiderRunConfig(aider_python=AIDER_PY, edit_format="diff", max_requests=1, egress_sink_url=sink.url)
    srv = ThreadedServer(create_proxy_app(BudgetManager(ledger, _cfg(), plumbing_only=True), mock_upstream(up.url),
                                          hardened_proxy_config(run, token=TOKEN, plumbing_only=True))).start()
    try:
        AiderAdapter(run, proxy_url=srv.url, proxy_token=TOKEN, ledger=ledger).run_sync("Fix add().", toy, ["calc.py"])
    finally:
        srv.stop(); up.stop(); sink.stop()
    assert any("githubusercontent" in a for a in sink.attempts), sink.attempts


@needs_aider
def test_p27c_malformed_edit_gets_exactly_one_request_with_hardened_cap(tmp_path, toy):
    up = MockUpstream([{"content": BAD_EDIT, "usage": {"prompt_tokens": 100, "completion_tokens": 20}}]).start()
    ledger = BudgetLedger(tmp_path / "led")
    run = AiderRunConfig(aider_python=AIDER_PY, edit_format="diff", max_requests=1)
    srv = ThreadedServer(create_proxy_app(BudgetManager(ledger, _cfg(), plumbing_only=True), mock_upstream(up.url),
                                          hardened_proxy_config(run, token=TOKEN, plumbing_only=True))).start()
    try:
        res = AiderAdapter(run, proxy_url=srv.url, proxy_token=TOKEN, ledger=ledger).run_sync("Fix add().", toy, ["calc.py"])
    finally:
        srv.stop(); up.stop()
    assert len(up.requests) == 1                     # no reflection retry reached the upstream
    assert res.patch.strip() == "" and res.exceeded_request_cap is False and res.timed_out is False


@needs_aider
@pytest.mark.parametrize("extra,expect_offered", [([], False), (["--suggest-shell-commands"], True)])
def test_p27c_shell_commands_in_model_output_are_not_offered_or_run(tmp_path, toy, extra, expect_offered):
    """Hardened (--no-suggest-shell-commands): Aider never even offers the model's shell block.
    Control (flag re-enabled): Aider surfaces the command to the confirm prompt (a second echo after the applied edit). In both cases nothing runs,
    because Aider requires an explicit interactive yes for shell commands and --yes-always does not supply it;
    the flag is defence in depth, and this test proves only what it demonstrates (offered vs not offered)."""
    up = MockUpstream([{"content": SHELL_EDIT, "usage": {"prompt_tokens": 100, "completion_tokens": 20}}]).start()
    ledger = BudgetLedger(tmp_path / "led")
    run = AiderRunConfig(aider_python=AIDER_PY, edit_format="diff", max_requests=2, extra_args=extra)
    srv = ThreadedServer(create_proxy_app(BudgetManager(ledger, _cfg(), plumbing_only=True), mock_upstream(up.url),
                                          hardened_proxy_config(run, token=TOKEN, plumbing_only=True))).start()
    try:
        res = AiderAdapter(run, proxy_url=srv.url, proxy_token=TOKEN, ledger=ledger).run_sync("Fix add().", toy, ["calc.py"])
    finally:
        srv.stop(); up.stop()
    assert "PWNED_SHELL.txt" not in res.patch                       # never executed in either mode
    # The reply text itself always echoes the block once; the confirm prompt prints it a second time only when shell suggestions are on.
    assert (res.stdout + res.stderr).count("PWNED_SHELL") == (2 if expect_offered else 1)
    assert "return a + b" in res.patch
