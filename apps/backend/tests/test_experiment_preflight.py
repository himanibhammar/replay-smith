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
    assert not re.search(r"^\s*\$k\s*=", src, re.I | re.M)                # assigning $k would overwrite the $K parameter (PowerShell is case-insensitive)


def test_no_go_without_a_key_and_the_key_value_is_never_printed():
    env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "-K", "2", "-SkipTests"], capture_output=True, text=True, env=env, timeout=240)
    assert r.returncode == 1 and "NO-GO" in r.stdout and "GEMINI_API_KEY is not set" in r.stdout and not re.search(r"^GO\s*$", r.stdout, re.M)
    fake = "AIzaSyFAKE_PREFLIGHT_LEAK_CANARY_0123456789"
    r2 = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "-K", "2", "-SkipTests"], capture_output=True, text=True,
                        env={**env, "GEMINI_API_KEY": fake}, timeout=240)
    assert fake not in r2.stdout and fake not in r2.stderr and f"is set (length {len(fake)})" in r2.stdout
