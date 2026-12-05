"""Prompt 28 Task 5: real Gemini upstream adapter against a LOCAL httpx.MockTransport. No network, no real key."""
import asyncio
import json
from datetime import date

import httpx
import pytest

from replaysmith.engine.budget import BudgetLedger, BudgetManager
from replaysmith.engine.budget.config import GEMINI_MODEL, default_budget_config, gemini_budget_config
from replaysmith.engine.budget.proxy import ProxyConfig, create_proxy_app
from replaysmith.engine.budget.serving import ThreadedServer
from replaysmith.engine.budget.upstreams import GeminiUpstream, NotConfigured, UpstreamHTTPError, UpstreamTransportError

FAKE = "AIzaSyFAKE_KEY_FOR_TEST_0123456789abc"
TOKEN = "test-proxy-token-123456"
PAYLOAD = {"model": "ignored-by-adapter", "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
           "max_tokens": 64, "temperature": 0.2, "tools": [{"type": "function"}], "stream": True, "stream_options": {"x": 1},
           "user": "someone", "metadata": {"leak": "me"}}
OK = {"choices": [{"message": {"role": "assistant", "content": "ok"}}],
      "usage": {"prompt_tokens": 20, "completion_tokens": 3, "total_tokens": 223}}   # 200 hidden thinking tokens


class Spy:
    def __init__(self, status=200, body=None):
        self.calls, self.status, self.body = [], status, body if body is not None else OK

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return httpx.Response(self.status, json=self.body)


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE)


def make(spy, **kw):
    return GeminiUpstream(gemini_budget_config(), GEMINI_MODEL, transport=httpx.MockTransport(spy), **kw)


def test_request_shape_allowlist_and_auth_header(key):
    spy = Spy()
    out = asyncio.run(make(spy).chat(PAYLOAD, 5.0))
    (req,) = spy.calls
    assert str(req.url) == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert req.headers["authorization"] == f"Bearer {FAKE}"
    body = json.loads(req.content)
    assert body == {"messages": PAYLOAD["messages"], "max_tokens": 64, "temperature": 0.2, "model": GEMINI_MODEL,
                    "stream": False, "reasoning_effort": "low"}          # tools/stream_options/user/metadata dropped
    assert FAKE not in req.content.decode()
    assert out["choices"][0]["message"]["content"] == "ok"


def test_usage_normalised_so_hidden_thinking_is_billed():
    d = GeminiUpstream.normalise_usage(json.loads(json.dumps(OK)))
    assert d["usage"]["completion_tokens"] == 203 and d["usage"]["raw"]["completion_tokens"] == 3
    # already-inclusive usage is left alone
    d2 = GeminiUpstream.normalise_usage({"usage": {"prompt_tokens": 20, "completion_tokens": 50, "total_tokens": 70}})
    assert d2["usage"]["completion_tokens"] == 50


@pytest.mark.parametrize("status", [400, 403, 429, 500])
def test_error_bodies_scrubbed_single_attempt_no_retry(key, status):
    spy = Spy(status, {"error": {"message": f"API key {FAKE} not valid", "status": "PERMISSION_DENIED", "code": status}})
    with pytest.raises(UpstreamHTTPError) as ei:
        asyncio.run(make(spy).chat(PAYLOAD, 5.0))
    assert len(spy.calls) == 1 and ei.value.status == status
    assert FAKE not in json.dumps(ei.value.body) and FAKE not in str(ei.value) and "[REDACTED]" in ei.value.body["error"]["message"]


def test_transport_error_is_not_retried_and_leaks_nothing(key):
    calls = []

    def boom(request):
        calls.append(1)
        raise httpx.ConnectTimeout(f"timed out contacting {FAKE}")

    with pytest.raises(UpstreamTransportError) as ei:
        asyncio.run(GeminiUpstream(gemini_budget_config(), GEMINI_MODEL, transport=httpx.MockTransport(boom)).chat(PAYLOAD, 1.0))
    assert len(calls) == 1 and FAKE not in str(ei.value) and FAKE not in repr(ei.value.__cause__)


def test_refusals_unchanged(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(NotConfigured):
        GeminiUpstream(gemini_budget_config(), GEMINI_MODEL)                     # no key
    monkeypatch.setenv("GEMINI_API_KEY", FAKE)
    with pytest.raises(NotConfigured) as ei:
        GeminiUpstream(gemini_budget_config(), "gemini-3.6-flash")               # other model: UNVERIFIED / no entry
    assert FAKE not in str(ei.value)
    with pytest.raises(NotConfigured):
        GeminiUpstream(default_budget_config(), GEMINI_MODEL)                    # default config has no verified price


def test_price_entry_is_sourced_dated_and_expires_with_the_intro_price():
    cfg = gemini_budget_config()
    p = cfg.price_for(GEMINI_MODEL)
    assert (p.input_usd_per_mtok, p.output_usd_per_mtok, p.status, p.verified_on) == (0.75, 3.75, "VERIFIED", "2026-12-05")
    assert p.price_source_url.startswith("https://aistudio.google.com/docs/pricing") and cfg.fx.verified_on == "2026-12-04"
    assert p.is_usable(date(2026, 12, 31)) and not p.is_usable(date(2027, 1, 1))
    assert cfg.price_for("gemini-PLACEHOLDER").is_usable() is False


def test_dry_run_describes_request_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    up = GeminiUpstream(gemini_budget_config(), GEMINI_MODEL, require_key=False)
    d = up.describe_request(PAYLOAD)
    assert d["headers"]["Authorization"] == "Bearer <REDACTED>" and d["body"]["reasoning_effort"] == "low"
    assert "tools" not in d["body"]


def test_through_proxy_ledger_has_no_key_and_charges_normalised_usage(tmp_path, key):
    cfg = gemini_budget_config()
    spy = Spy()
    mgr = BudgetManager(BudgetLedger(tmp_path / "led"), cfg)
    app = create_proxy_app(mgr, make(spy), ProxyConfig(token=TOKEN, max_tokens_ceiling=256, purpose="smoke"))
    with ThreadedServer(app) as srv, httpx.Client(base_url=srv.url, timeout=30) as c:
        r = c.post("/v1/chat/completions", json={"model": GEMINI_MODEL, "messages": PAYLOAD["messages"], "max_tokens": 9999},
                   headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and len(spy.calls) == 1
    assert json.loads(spy.calls[0].content)["max_tokens"] == 256            # proxy clamp still applies
    ledger_text = (tmp_path / "led").read_text(encoding="utf-8") if (tmp_path / "led").is_file() else "".join(
        p.read_text(encoding="utf-8", errors="replace") for p in (tmp_path / "led").rglob("*") if p.is_file())
    assert FAKE not in ledger_text and TOKEN not in ledger_text
    entries = mgr.ledger.read_entries()
    rec = [e for e in entries if e["kind"] == "reconcile"][-1]
    assert rec["output_tokens"] == 203 and rec["input_tokens"] == 20 and rec["outcome"] == "OK"
    reserve = [e for e in entries if e["kind"] == "reserve"][-1]
    assert reserve["thinking_tokens"] == 1024                                # worst-case reservation includes the thinking allowance
