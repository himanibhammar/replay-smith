"""GEMINI_API_KEY may be read ONLY by the budget proxy's upstream module and its process runner; nothing else in src may reference it."""
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "replaysmith"
# upstreams.py is the proxy upstream; gemini_smoke.py is the proxy process runner (it builds the redaction scrubber from the key)
ALLOWED = {Path("engine/budget/upstreams.py"), Path("engine/budget/gemini_smoke.py")}


def test_only_the_proxy_upstream_module_reads_gemini_api_key():
    offenders = []
    for p in SRC.rglob("*.py"):
        rel = p.relative_to(SRC)
        if rel in ALLOWED:
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        if "GEMINI_API_KEY" in t and "os.environ" in t and any(
                ("GEMINI_API_KEY" in ln and ("environ" in ln or "getenv" in ln)) for ln in t.splitlines()):
            offenders.append(str(rel))
    assert offenders == []


def test_direct_client_ignores_gemini_api_key(monkeypatch):
    from replaysmith.engine.repair.provider.client import ProviderFactory
    from replaysmith.engine.repair.provider.gemini_client import GeminiClient
    monkeypatch.setenv("GEMINI_API_KEY", "FAKE-NOT-A-REAL-KEY-0123456789")
    monkeypatch.delenv("REPAIR_LLM_API_KEY", raising=False)
    assert GeminiClient().api_key is None
    assert ProviderFactory.get_default_config("gemini").api_key is None
