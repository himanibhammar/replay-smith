import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "preflight_real_run.ps1"
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="PowerShell 5.1 script")


def test_script_makes_no_network_calls_and_never_echoes_the_key_variable():
    src = SCRIPT.read_text(encoding="utf-8")
    for needle in ("Invoke-WebRequest", "Invoke-RestMethod", "generativelanguage", "curl", "wget", "--i-have-approval -"):
        assert needle not in src.replace("Run (needs the owner's explicit approval first)", "") or needle == "--i-have-approval -"
    assert "Write-Host" in src and not re.search(r"Write-Host[^\n]*\$apiKeyValue(?!\.Length)", src)
    assert not re.search(r"^\s*\$study\s*=", src, re.I | re.M)            # assigning $study would overwrite the $Study parameter (PowerShell is case-insensitive)


def test_no_go_without_a_key_and_the_key_value_is_never_printed():
    env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
    env["REPLAYSMITH_PREFLIGHT_NO_USER_ENV"] = "1"          # the script also falls back to the User-level variable; this switch makes the test independent of the owner's real setup
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "-Study", "primary", "-SkipTests"], capture_output=True, text=True, env=env, timeout=240)
    assert r.returncode == 1 and "NO-GO" in r.stdout and "GEMINI_API_KEY is not set" in r.stdout and not re.search(r"^GO\s*$", r.stdout, re.M)
    fake = "AIzaSyFAKE_PREFLIGHT_LEAK_CANARY_0123456789"
    r2 = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "-Study", "primary", "-SkipTests"], capture_output=True, text=True,
                        env={**env, "GEMINI_API_KEY": fake}, timeout=240)
    assert fake not in r2.stdout and fake not in r2.stderr and f"is set (length {len(fake)})" in r2.stdout


def test_preflight_prints_the_worst_case_cost_of_both_studies_and_refuses_secondary_without_primary():
    env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
    env["REPLAYSMITH_PREFLIGHT_NO_USER_ENV"] = "1"
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "-Study", "secondary", "-SkipTests"], capture_output=True, text=True, env=env, timeout=240)
    assert r.returncode == 1 and "NO-GO" in r.stdout
    assert "primary" in r.stdout and "secondary" in r.stdout and "45 attempts" in r.stdout and "3 attempts" in r.stdout and "allocation INR 140" in r.stdout and "allocation INR 30" in r.stdout
    assert "secondary (iterative, exploratory) study refused" in r.stdout
    r2 = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "-Study", "secondary", "-AllowSecondaryWithoutPrimary", "-SkipTests"],
                        capture_output=True, text=True, env=env, timeout=240)
    assert "explicit override" in r2.stdout and "secondary (iterative, exploratory) study refused" not in r2.stdout
