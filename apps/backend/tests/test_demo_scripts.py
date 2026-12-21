"""The demo launch scripts: they parse on Windows PowerShell 5.1, are ASCII, never read or print the model key, and stop only what they started. Plus the read-only self-check facts."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = {n: ROOT / "scripts" / f"{n}.ps1" for n in ("demo_start", "demo_stop", "demo_preflight")}


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_script_is_ascii_and_never_reads_prints_or_stores_the_key(name):
    src = SCRIPTS[name].read_text(encoding="utf-8")
    assert src.isascii()
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    assert not re.search(r"GetEnvironmentVariable\s*\(\s*['\"]GEMINI", code, re.I)
    assert not re.search(r"\$env:GEMINI_API_KEY\s*(?!=\s*\$null)[^=\s]", code) and not re.search(r"(Write-Host|echo|Out-File|Set-Content|Add-Content)[^\n]*GEMINI_API_KEY", code)
    assert not re.search(r"HKCU|Environment\\\\|reg\s+query", code, re.I)


def test_start_removes_the_key_from_what_it_starts_and_records_pids():
    src = SCRIPTS["demo_start"].read_text(encoding="utf-8")
    assert "$env:GEMINI_API_KEY = $null" in src and "demo_pids.json" in src and "127.0.0.1" in src
    assert src.index("$env:GEMINI_API_KEY = $null") < src.index("Start-Process")           # cleared BEFORE either process is started
    assert "-ArgumentList \"-m\", \"replaysmith.workspace_api\"" in src and "GEMINI" not in src.split("Start-Process", 1)[1].replace("$env:GEMINI_API_KEY", "")


def test_stop_only_stops_recorded_pids_after_checking_the_start_time():
    src = SCRIPTS["demo_stop"].read_text(encoding="utf-8")
    assert "demo_pids.json" in src and "StartTime" in src and "taskkill.exe /PID" in src
    assert not re.search(r"Stop-Process\s+-Name|taskkill[^\n]*/IM|Get-Process\s+(node|python)\b(?!.*-Id)", src, re.I)


@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell required")
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_script_parses_on_windows_powershell(name):
    cmd = ("$e = $null; $t = $null; [void][System.Management.Automation.Language.Parser]::ParseFile($env:SCRIPT_UNDER_TEST, [ref]$t, [ref]$e); "
           "if ($e) { $e | ForEach-Object { $_.ToString() }; exit 1 } else { 'ok' }")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, env={**os.environ, "SCRIPT_UNDER_TEST": str(SCRIPTS[name])})
    assert r.returncode == 0 and "ok" in r.stdout, r.stdout + r.stderr


def test_selfcheck_reports_integrity_and_the_three_canonical_hashes():
    from replaysmith.demo import selfcheck
    f = selfcheck.facts()
    assert f["all_bundles_ok"] and f["real_bundle_for_every_scenario"] and f["canonical_ok"]
    assert set(f["canonical"]) == {"bug001_source", "canonical_regression_test", "localization_report"}
    text = str(f)
    assert "AIza" not in text and "\\Users\\" not in text and "diff --git" not in text
