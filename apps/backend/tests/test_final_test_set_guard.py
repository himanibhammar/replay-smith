"""The final test set may be read only by guarded scripts (Prompt 32, Task A)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ALLOWED = {"final_guard.py", "generate_final_test_set.py", "run_flow_comparison.py", "final_evaluation.py"}


def test_only_guarded_scripts_mention_the_final_directory():
    offenders = []
    for base in ("scripts", "apps/backend/src"):
        for p in (ROOT / base).rglob("*.py"):
            txt = p.read_text(encoding="utf-8", errors="ignore")
            if ("final_test_set" in txt or "FINAL_DIR" in txt) and p.name not in ALLOWED:
                offenders.append(str(p.relative_to(ROOT)))
    assert offenders == []


def test_allowed_readers_call_the_guard():
    for name in ALLOWED - {"final_guard.py"}:
        p = ROOT / "scripts" / name
        if p.exists():
            assert "require_final(" in p.read_text(encoding="utf-8")


def test_guard_refuses_without_final_flag():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_final_test_set.py")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode != 0 and "--final" in (r.stdout + r.stderr)


def test_guard_refuses_on_dirty_tree(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import final_guard
    monkeypatch.setattr(final_guard, "_git", lambda *a: " M something" if a[0] == "status" else "abc")
    try:
        final_guard.require_final(True)
        assert False, "should have exited"
    except SystemExit as e:
        assert "dirty" in str(e)
