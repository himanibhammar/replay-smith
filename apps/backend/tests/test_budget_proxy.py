"""Prompt 27A Task 3: budget proxy against the LOCAL mock upstream (synthetic TEST-ONLY prices, no hosted LLM)."""

import logging
import time
from pathlib import Path

import httpx
import pytest

from replaysmith.engine.budget import (
    BudgetConfig,
    BudgetLedger,
    BudgetManager,
    FxRate,
    ModelPrice,
    SecretScrubber,
    default_budget_config,
)
from replaysmith.engine.budget.mock_upstream import MockUpstream
from replaysmith.engine.budget.proxy import ProxyConfig, create_proxy_app
from replaysmith.engine.budget.redaction import SecretScrubbingFilter
from replaysmith.engine.budget.serving import ThreadedServer
from replaysmith.engine.budget.upstreams import GeminiUpstreamStub, NotConfigured, mock_upstream

TOKEN = "test-proxy-token-123456"
BODY = {"model": "test-model", "messages": [{"role": "user", "content": "hello"}]}


def _cfg(cap: float = 200.0) -> BudgetConfig:
    return BudgetConfig(
        project_cap_inr=cap,
        prices={"test-model": ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=4.0, price_source_url="TEST-ONLY",
                                         verified_on="2000-01-01", status="VERIFIED")},
        fx=FxRate(usd_to_inr=100.0, source_url="TEST-ONLY", verified_on="2000-01-01", status="VERIFIED"),
    )


class Rig:
    def __init__(self, tmp_path: Path, script=None, cfg=None, **proxy_kw) -> None:
        self.up = MockUpstream(script).start()
        self.manager = BudgetManager(BudgetLedger(tmp_path / "ledger"), cfg or _cfg(), plumbing_only=True)
        pc = ProxyConfig(token=TOKEN, **{"max_tokens_ceiling": 256, **proxy_kw})
        self.app = create_proxy_app(self.manager, mock_upstream(self.up.url), pc)
        self.srv = ThreadedServer(self.app).start()
        self.http = httpx.Client(base_url=self.srv.url, timeout=30)

    def post(self, body=None, token=TOKEN, **kw):
        h = {"Authorization": f"Bearer {token}"} if token else {}
        return self.http.post("/v1/chat/completions", json=body or BODY, headers=h, **kw)

    def close(self):
        self.http.close()
        self.srv.stop()
        self.up.stop()


@pytest.fixture
def rig(tmp_path):
    made = []

    def make(**kw):
        r = Rig(tmp_path / f"r{len(made)}", **kw)
        made.append(r)
        return r

    yield make
    for r in made:
        r.close()


def _entries(r, kind=None):
    es = r.manager.ledger.read_entries()
    return [e for e in es if kind is None or e["kind"] == kind]


def test_proxy_binds_loopback_only(rig):
    r = rig()
    assert r.srv.url.startswith("http://127.0.0.1:")
    assert r.up.url.startswith("http://127.0.0.1:")


def test_normal_call_is_metered(rig):
    r = rig(script=[{"content": "hi", "usage": {"prompt_tokens": 11, "completion_tokens": 7}}])
    resp = r.post()
    assert resp.status_code == 200 and resp.json()["choices"][0]["message"]["content"] == "hi"
    assert resp.headers["x-replaysmith-usage-estimated"] == "false"
    rec = _entries(r, "reconcile")[0]
    assert (rec["input_tokens"], rec["output_tokens"], rec["outcome"], rec["usage_estimated"]) == (11, 7, "OK", False)
    assert rec["cost_inr"] == pytest.approx((11 * 1 + 7 * 4) / 1e6 * 100)
    assert rec["plumbing_only"] is True and rec["provider"] == "mock"
    assert r.manager.ledger.state().reserved_inr == 0


def test_missing_usage_falls_back_to_flagged_estimate(rig):
    r = rig(script=[{"content": "x" * 30, "usage": "omit"}])
    resp = r.post()
    assert resp.status_code == 200 and resp.headers["x-replaysmith-usage-estimated"] == "true"
    rec = _entries(r, "reconcile")[0]
    assert rec["usage_estimated"] is True and rec["output_tokens"] == 10 and rec["input_tokens"] > 0


def test_auth_required_and_upstream_untouched(rig):
    r = rig()
    assert r.post(token=None).status_code == 401
    assert r.post(token="wrong-token-value").status_code == 401
    assert r.http.get("/v1/models").status_code == 401
    assert r.http.get("/v1/models", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
    assert r.up.requests == []


def test_budget_exhaustion_refused_before_contacting_upstream(rig):
    r = rig(cfg=_cfg(cap=0.01))  # reserve for 256 output tokens (~INR 0.1) cannot fit
    resp = r.post()
    assert resp.status_code == 402 and resp.json()["error"]["code"] == "budget_project_cap_exceeded"
    assert r.up.requests == []  # upstream received ZERO requests
    assert r.app.state.upstream_attempts == 0


def test_unverified_price_refused_before_contacting_upstream(rig):
    r = rig(cfg=default_budget_config())
    resp = r.post(body={"model": "gemini-PLACEHOLDER", "messages": BODY["messages"]})
    assert resp.status_code == 402 and resp.json()["error"]["code"] == "budget_price_unverified"
    assert r.up.requests == []


def test_max_tokens_clamped_and_streaming_forced_off(rig):
    r = rig()
    r.post(body={**BODY, "max_tokens": 999_999, "max_completion_tokens": 5, "stream": True, "stream_options": {"x": 1}})
    sent = r.up.requests[0]["body"]
    assert sent["max_tokens"] == 256 and sent["stream"] is False
    assert "max_completion_tokens" not in sent and "stream_options" not in sent
    r.post(body={**BODY})  # no max_tokens -> ceiling
    assert r.up.requests[1]["body"]["max_tokens"] == 256
    r.post(body={**BODY, "max_tokens": 10})
    assert r.up.requests[2]["body"]["max_tokens"] == 10


@pytest.mark.parametrize("status", [500, 429])
def test_no_retry_on_upstream_error(rig, status):
    r = rig(script=[{"status": status}, {"content": "would succeed on a retry"}])
    resp = r.post()
    assert resp.status_code == status
    time.sleep(1.0)
    assert len(r.up.requests) == 1  # exactly one upstream attempt
    rec = _entries(r, "reconcile")[0]
    assert rec["outcome"] == f"UPSTREAM_HTTP_{status}" and rec["cost_inr"] == 0
    assert r.manager.ledger.state().reserved_inr == 0


def test_no_retry_on_timeout_and_reservation_charged(rig):
    # Deadline margin: building the upstream httpx client alone (create_ssl_context) takes ~1 s on some Windows machines, so a 1 s deadline could
    # expire before the request reached the mock (0 upstream requests). 3 s leaves room; the upstream delay stays well above the deadline.
    r = rig(script=[{"delay": 10, "content": "late"}], request_deadline_seconds=3.0)
    t0 = time.monotonic()
    resp = r.post()
    assert resp.status_code == 504 and time.monotonic() - t0 < 8
    time.sleep(1.0)
    assert len(r.up.requests) == 1
    rec = _entries(r, "reconcile")[0]
    assert rec["outcome"] == "UPSTREAM_TIMEOUT" and rec["usage_estimated"] is True
    assert rec["cost_inr"] == pytest.approx(_entries(r, "reserve")[0]["cost_inr"])  # ambiguous -> charged at reservation


def test_body_size_and_request_count_limits(rig):
    r = rig(max_body_bytes=500, max_requests=2)
    assert r.post(body={**BODY, "messages": [{"role": "user", "content": "x" * 2000}]}).status_code == 413
    assert r.post().status_code == 200  # oversized (413) requests are rejected before the per-run counter
    assert r.post().status_code == 200
    assert r.post().status_code == 429  # third counted request exceeds max_requests=2
    assert len(r.up.requests) == 2


def test_gemini_stub_never_calls_out_and_never_leaks_key(monkeypatch):
    fake = "AIzaSyFAKE_KEY_FOR_TEST_0123456789abc"
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(NotConfigured):
        GeminiUpstreamStub(default_budget_config(), "gemini-PLACEHOLDER")
    monkeypatch.setenv("GEMINI_API_KEY", fake)
    with pytest.raises(NotConfigured) as ei:  # key present but prices unverified
        GeminiUpstreamStub(default_budget_config(), "gemini-PLACEHOLDER")
    assert fake not in str(ei.value)
    stub = GeminiUpstreamStub(_cfg(), "test-model")  # verified synthetic prices
    import asyncio

    with pytest.raises(NotConfigured) as ei2:
        asyncio.run(stub.chat({}, 1.0))
    assert fake not in str(ei2.value)


def test_secret_scrubbing_filter_and_ledger_never_contain_key(rig, caplog):
    fake = "AIzaSyFAKE_KEY_FOR_TEST_0123456789abc"
    scr = SecretScrubber([fake])
    logger = logging.getLogger("replaysmith.budget.proxy")
    logger.addFilter(SecretScrubbingFilter(scr))
    with caplog.at_level(logging.INFO, logger="replaysmith.budget.proxy"):
        logger.warning("upstream said Authorization: Bearer %s and key=%s", fake, fake)
        try:
            raise RuntimeError(f"boom {fake}")
        except RuntimeError:
            logger.exception("failed %s", fake)
        r = rig()
        r.post(body={**BODY, "messages": [{"role": "user", "content": f"my key is {fake}"}]})
    logs = "\n".join(rec.getMessage() + (rec.exc_text or "") for rec in caplog.records)
    assert fake not in logs and "[REDACTED]" in logs
    ledger_blob = r.manager.ledger.ledger_path.read_text(encoding="utf-8") + r.manager.ledger.total_path.read_text(encoding="utf-8")
    assert fake not in ledger_blob and "my key is" not in ledger_blob  # hashes/counts only, never prompts
    logger.filters[:] = [f for f in logger.filters if not (isinstance(f, SecretScrubbingFilter) and f.scrubber is scr)]


def test_only_local_mock_upstreams_contacted(rig):
    r = rig()
    r.post()
    providers = {e["provider"] for e in _entries(r)}
    assert providers <= {"mock", "ollama"}
    assert r.up.url.startswith("http://127.0.0.1:")


def test_circuit_breaker_stops_client_side_retry_spend(rig):
    r = rig(script=[{"status": 500}], max_consecutive_failures=2)
    codes = [r.post().status_code for _ in range(5)]
    assert codes == [500, 500, 503, 503, 503]
    assert len(r.up.requests) == 2  # later attempts refused without touching the upstream
    assert r.manager.ledger.state().reserved_inr == 0


def test_circuit_breaker_resets_after_success(rig):
    r = rig(script=[{"status": 500}, {"content": "ok"}, {"status": 500}, {"content": "ok"}], max_consecutive_failures=2)
    assert [r.post().status_code for _ in range(4)] == [500, 200, 500, 200]
