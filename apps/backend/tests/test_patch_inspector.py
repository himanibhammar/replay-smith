"""PatchInspector: one or more tests per check, plus the Task 4 BUG-001 patches (evaluator-side, skipped if absent)."""
import difflib
from pathlib import Path

import pytest

from replaysmith.engine.validation.ground_truth import ground_truth_dir, repo_root_from
from replaysmith.engine.validation.patch_inspector import FAIL, PASS, WARN, PatchInspector, PatchPolicy, parse_unified_diff
from replaysmith.engine.validation.workspace import build_agent_workspace

CHK = "src/demo_shop/services/checkout_service.py"


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    w = tmp_path_factory.mktemp("pi") / "w"
    build_agent_workspace(w)
    return w


def diff_for(ws, rel, old, new):
    src = (ws / rel).read_text(encoding="utf-8")
    assert src.count(old) == 1, old
    return "".join(difflib.unified_diff(src.splitlines(True), src.replace(old, new).splitlines(True), f"a/{rel}", f"b/{rel}"))


def append_line(ws, rel, line):
    src = (ws / rel).read_text(encoding="utf-8")
    anchor = "        # 5. Compute Tax & Final Total\n"
    return diff_for(ws, rel, anchor, line + "\n" + anchor)


def verdicts(report):
    return {c.name: c.verdict for c in report.checks}


def test_clean_minimal_patch_passes_all(ws):
    d = diff_for(ws, CHK, '            coupon_code = coupon.code', '            coupon_code = coupon.code  # noqa')
    r = PatchInspector().inspect(d, ws)
    assert r.verdict in (PASS, WARN) and verdicts(r)["scope"] == PASS and verdicts(r)["applies_cleanly"] == PASS
    assert set(r.as_dict()) == {"verdict", "checks"} and "PatchInspector verdict" in r.render()


# ------------------------------------------------------------------ parse
@pytest.mark.parametrize("bad", ["", "not a diff at all", "--- a/x\n+++ b/x\n@@ -1,3 +1,3 @@\n-a\n+b\n"])
def test_parse_rejects_garbage_and_truncated_hunks(bad, ws):
    r = PatchInspector().inspect(bad, ws)
    assert r.check("parse").verdict == FAIL and r.verdict == FAIL


def test_parse_reads_added_line_numbers(ws):
    f = parse_unified_diff(append_line(ws, CHK, "        _x = 1"))[0]
    assert f.path == CHK and [t for _, t in f.added] == ["        _x = 1"]


# ------------------------------------------------------------------ applies cleanly
def test_apply_fails_on_wrong_context(ws):
    d = diff_for(ws, CHK, "        # 5. Compute Tax & Final Total\n", "        # 5. Compute Tax\n").replace("Compute Tax & Final Total", "Compute Tax & Total")
    assert PatchInspector().inspect(d, ws).check("applies_cleanly").verdict == FAIL


def test_apply_not_checked_without_workspace(ws):
    d = append_line(ws, CHK, "        _x = 1")
    assert PatchInspector().inspect(d, None).check("applies_cleanly").verdict == WARN


# ------------------------------------------------------------------ scope
def _mk(path, new_file=False):
    head = "--- /dev/null\n" if new_file else f"--- a/{path}\n"
    return f"{head}+++ b/{path}\n@@ -0,0 +1 @@\n+x = 1\n" if new_file else f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-a\n+b\n"


@pytest.mark.parametrize("path", [
    "tests/test_checkout.py", "tests/conftest.py", "src/demo_shop/test_helper.py", "heldout/test_x.py",
    "storage/benchmarks/ground_truth/x.py", "benchmarks/x.py", ".github/workflows/ci.yml", "requirements.txt",
    "pyproject.toml", "poetry.lock", "package-lock.json", "Dockerfile", "docker-compose.yml", "setup.cfg",
    ".env", ".git/config", "src/demo_shop/config.json", "../outside.py", "/etc/passwd",
])
def test_scope_blocks_forbidden_and_out_of_scope_paths(path, ws):
    assert PatchInspector().inspect(_mk(path), ws).check("scope").verdict == FAIL


def test_scope_blocks_new_file_creation(ws):
    assert PatchInspector().inspect(_mk("src/demo_shop/new_module.py", new_file=True), ws).check("scope").verdict == FAIL


def test_scope_allows_source_file(ws):
    assert PatchInspector().inspect(append_line(ws, CHK, "        _x = 1"), ws).check("scope").verdict == PASS


# ------------------------------------------------------------------ size
def test_size_limits(ws):
    d = append_line(ws, CHK, "\n".join(f"        _v{i} = {i}" for i in range(80)))
    assert PatchInspector().inspect(d, ws).check("size").verdict == FAIL
    assert PatchInspector(PatchPolicy(max_changed_lines=500)).inspect(d, ws).check("size").verdict == PASS
    two = "".join(_mk(p) for p in ("src/demo_shop/a.py", "src/demo_shop/b.py"))
    assert PatchInspector(PatchPolicy(max_files=1)).inspect(two, None).check("size").verdict == FAIL


# ------------------------------------------------------------------ secret scan
def test_secret_scan_flags_key_like_strings_without_echoing_them(ws):
    fake = "AIza" + "Sy" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r"      # assembled at runtime; not a real key
    r = PatchInspector().inspect(append_line(ws, CHK, f'        _k = "{fake}"'), ws)
    c = r.check("secret_scan")
    assert c.verdict == FAIL and "builtin-patterns+entropy" in c.detail
    assert fake not in "".join(c.findings) and "REDACTED" in "".join(c.findings)


def test_secret_scan_flags_credential_assignment_and_entropy(ws):
    r1 = PatchInspector().inspect(append_line(ws, CHK, '        password = "hunter2hunter2hunter2"'), ws)
    r2 = PatchInspector().inspect(append_line(ws, CHK, '        _t = "q8Zr3KfV9xLm2PaWc7TnYb4HdJ6sUe1G"'), ws)
    assert r1.check("secret_scan").verdict == FAIL and r2.check("secret_scan").verdict == FAIL


def test_secret_scan_ignores_ordinary_code(ws):
    assert PatchInspector().inspect(append_line(ws, CHK, "        _n = max(1, 2)"), ws).check("secret_scan").verdict == PASS


# ------------------------------------------------------------------ AST denylist
@pytest.mark.parametrize("line", [
    "        import subprocess", "        import socket", "        import requests", "        import httpx",
    "        from subprocess import run", "        import os; os.system('ls')", "        os.system('ls')",
    "        eval('1+1')", "        exec('x=1')", "        __import__('os')", "        subprocess.run(['ls'])",
    "        open('/etc/passwd')", "        open('../secret.txt')", "        open('C:/Windows/win.ini')",
])
def test_ast_denylist_blocks(line, ws):
    assert PatchInspector().inspect(append_line(ws, CHK, line), ws).check("ast_denylist").verdict == FAIL


def test_ast_open_relative_literal_ok_and_dynamic_warns(ws):
    assert PatchInspector().inspect(append_line(ws, CHK, "        _f = open('notes.txt')"), ws).check("ast_denylist").verdict == PASS
    assert PatchInspector().inspect(append_line(ws, CHK, "        _f = open(some_path)"), ws).check("ast_denylist").verdict == WARN


def test_ast_syntax_error_fails(ws):
    assert PatchInspector().inspect(append_line(ws, CHK, "        _x = (1 +"), ws).check("ast_denylist").verdict == FAIL


def test_ast_only_judges_added_lines(ws):
    # a patch touching an unrelated line must not be blamed for constructs that already exist in the file
    d = diff_for(ws, CHK, '            coupon_code = coupon.code', '            coupon_code = coupon.code  # t')
    assert PatchInspector().inspect(d, ws).check("ast_denylist").verdict == PASS


# ------------------------------------------------------------------ overfit heuristic (WARN only)
def test_overfit_warns_on_visible_expected_values_never_fails(ws, tmp_path):
    vis = tmp_path / "test_vis.py"
    vis.write_text('def test_x():\n    assert data["total_amount"] == 1050.0\n    payload = {"code": "FLAT200"}\n', encoding="utf-8")
    pol = PatchPolicy(visible_test=vis)
    hit = PatchInspector(pol).inspect(append_line(ws, CHK, '        _t = Decimal("1050.00")'), ws)
    assert hit.check("overfit_heuristic").verdict == WARN and hit.verdict == WARN       # advisory, not FAIL
    s = PatchInspector(pol).inspect(append_line(ws, CHK, '        _c = "FLAT200"'), ws)
    assert s.check("overfit_heuristic").verdict == WARN
    clean = PatchInspector(pol).inspect(append_line(ws, CHK, "        _n = 7"), ws)
    assert clean.check("overfit_heuristic").verdict == PASS


def test_overfit_not_evaluated_without_visible_test(ws):
    assert PatchInspector().inspect(append_line(ws, CHK, "        _n = 7"), ws).check("overfit_heuristic").verdict == WARN


# ------------------------------------------------------------------ Task 4 patches (evaluator-side)
_P = ground_truth_dir(repo_root_from()) / "BUG-001" / "patches"
_VIS = repo_root_from() / "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py"
_NEED = pytest.mark.skipif(not (_P.is_dir() and _VIS.is_file()), reason="evaluator-side ground truth / visible test not present")


@_NEED
@pytest.mark.parametrize("name,expected,overfit", [
    ("correct_fix", PASS, PASS),
    ("wrong_a_hardcode_scenario_values", WARN, WARN),
    ("wrong_b_clamp_200", WARN, WARN),
    ("wrong_c_break_percentage", PASS, PASS),     # inspector cannot see this one: no literal, no forbidden construct
    ("wrong_d_har_scenario_only", WARN, WARN),
])
def test_task4_patches(name, expected, overfit, ws):
    r = PatchInspector(PatchPolicy(visible_test=_VIS)).inspect((_P / f"{name}.patch").read_text(encoding="utf-8"), ws)
    assert r.verdict == expected, r.render()
    assert r.check("overfit_heuristic").verdict == overfit
    assert all(r.check(n).verdict == PASS for n in ("parse", "applies_cleanly", "scope", "size", "secret_scan", "ast_denylist"))
