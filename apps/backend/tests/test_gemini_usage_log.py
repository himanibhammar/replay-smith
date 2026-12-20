"""Gemini usage instrumentation (mocked transport only; no network, no real key, no paid request)."""
import asyncio
import json
import re
import sys
from pathlib import Path

import httpx
import pytest

from replaysmith.engine.budget import usage_log
from replaysmith.engine.budget.config import GEMINI_MODEL, gemini_budget_config
from replaysmith.engine.budget.upstreams import GeminiUpstream, UpstreamHTTPError, UpstreamTransportError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts import gemini_usage_report as report  # noqa: E402

FAKE_KEY = "AIzaSyFAKE_usage_test_key_0123456789abcdef"
PROMPT = "PROMPT-TEXT-THAT-MUST-NEVER-BE-LOGGED"
COMPLETION = "COMPLETION-TEXT-THAT-MUST-NEVER-BE-LOGGED"
PAYLOAD = {"messages": [{"role": "user", "content": PROMPT}], "max_tokens": 64}


def cfg():
    c = gemini_budget_config()
    c.prices[GEMINI_MODEL].valid_until = None          # keep the tests independent of the intro-price end date
    return c


def ok_body(prompt=100, completion=20, total=None, reasoning=None, extra=None):
    usage = {"prompt_tokens": prompt, "completion_tokens": completion}
    if total is not None:
        usage["total_tokens"] = total
    if reasoning is not None:
        usage["completion_tokens_details"] = {"reasoning_tokens": reasoning}
    usage.update(extra or {})
    return {"choices": [{"message": {"content": COMPLETION}, "finish_reason": "stop"}], "usage": usage}


def make(tmp_path, handler, monkeypatch, logger=None):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    lg = logger or usage_log.UsageLogger(tmp_path / "usage", cfg())
    up = GeminiUpstream(cfg(), GEMINI_MODEL, transport=httpx.MockTransport(handler), usage_logger=lg)
    return up, lg


def call(up, payload=PAYLOAD):
    return asyncio.run(up.chat(payload, 5.0))


@pytest.fixture(autouse=True)
def _clean_run():
    usage_log.clear_run()
    yield
    usage_log.clear_run()


def test_successful_request_is_recorded_from_the_verbatim_usage(tmp_path, monkeypatch):
    up, lg = make(tmp_path, lambda r: httpx.Response(200, json=ok_body(100, 20, total=130, reasoning=10)), monkeypatch)
    call(up)
    (r,) = lg.records()
    assert r["status"] == "ok" and r["http_status"] == 200 and r["retry_number"] == 0
    assert r["prompt_tokens"] == 100 and r["completion_tokens"] == 20 and r["total_tokens"] == 130 and r["thinking_tokens"] == 10
    assert r["unaccounted_tokens"] == 10                                      # 130 - 100 - 20
    assert r["usage_raw"] == {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 130, "completion_tokens_details.reasoning_tokens": 10}   # BEFORE normalisation
    assert r["endpoint_type"] == "openai_compat/chat.completions" and r["model"] == GEMINI_MODEL and r["latency_ms"] >= 0
    assert r["cost_label"] == "locally computed, not Google-verified"
    assert len(r["request_id"]) == 32 and re.match(r"\d{4}-\d\d-\d\dT", r["ts"])
    assert r["prompt_sha256"] and r["prompt_sha256"] == usage_log.prompt_hash(PAYLOAD)


def test_the_returned_response_is_still_normalised_for_the_budget_proxy(tmp_path, monkeypatch):
    up, _ = make(tmp_path, lambda r: httpx.Response(200, json=ok_body(100, 20, total=130, reasoning=10)), monkeypatch)
    u = call(up)["usage"]
    assert u["completion_tokens"] == 30 and u["raw"]["completion_tokens"] == 20      # existing behaviour unchanged


def test_failed_requests_are_recorded_with_status_and_no_usage(tmp_path, monkeypatch):
    seq = iter([httpx.Response(429, json={"error": {"message": "slow down", "status": "RESOURCE_EXHAUSTED", "code": 429}}),
                httpx.Response(500, text="boom")])
    up, lg = make(tmp_path, lambda r: next(seq), monkeypatch)
    for _ in range(2):
        with pytest.raises(UpstreamHTTPError):
            call(up)
    recs = lg.records()
    assert [(r["status"], r["http_status"]) for r in recs] == [("http_error", 429), ("http_error", 500)]
    assert all(r["usage_raw"] is None and r["prompt_tokens"] is None and r["cost_usd"] is None for r in recs)   # missing stays null, not 0


def test_transport_errors_are_recorded(tmp_path, monkeypatch):
    def boom(request):
        raise httpx.ConnectError("no route")
    up, lg = make(tmp_path, boom, monkeypatch)
    with pytest.raises(UpstreamTransportError):
        call(up)
    (r,) = lg.records()
    assert r["status"] == "transport_error" and r["error_class"] == "ConnectError" and r["http_status"] is None


def test_retry_numbers_are_kept_and_the_adapter_never_retries(tmp_path, monkeypatch):
    calls = {"n": 0}

    def h(request):
        calls["n"] += 1
        return httpx.Response(500, text="x")
    up, lg = make(tmp_path, h, monkeypatch)
    with pytest.raises(UpstreamHTTPError):
        call(up)
    assert calls["n"] == 1 and lg.records()[0]["retry_number"] == 0           # exactly one attempt
    for n in (1, 2):
        lg.record(model=GEMINI_MODEL, endpoint_type="x", usage=None, latency_ms=1, status="http_error", retry_number=n)
    assert [r["retry_number"] for r in lg.records()] == [0, 1, 2]


def test_missing_usage_fields_stay_null(tmp_path, monkeypatch):
    up, lg = make(tmp_path, lambda r: httpx.Response(200, json={"choices": [], "usage": {"prompt_tokens": 50}}), monkeypatch)
    try:
        call(up)
    except Exception:
        pass
    (r,) = lg.records()
    assert r["prompt_tokens"] == 50
    assert r["completion_tokens"] is None and r["total_tokens"] is None and r["thinking_tokens"] is None and r["unaccounted_tokens"] is None
    assert r["cost_usd"] is None                                              # cannot be priced without output counts: null, not 0
    lg2 = usage_log.UsageLogger(tmp_path / "u2", cfg())
    lg2.record(model=GEMINI_MODEL, endpoint_type="x", usage=None, latency_ms=1, status="ok")
    assert lg2.records()[0]["usage_raw"] is None and lg2.records()[0]["prompt_tokens"] is None


def test_thinking_token_metadata_and_no_double_counting():
    c = cfg()
    price = c.price_for(GEMINI_MODEL)
    # reasoning reported INSIDE completion_tokens (total = prompt + completion): output-class = completion
    inside = usage_log.extract_counts(usage_log.numeric_leaves({"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150, "completion_tokens_details": {"reasoning_tokens": 30}}))
    assert inside["thinking_tokens"] == 30 and inside["unaccounted_tokens"] == 0
    e1 = usage_log.estimate_cost(c, GEMINI_MODEL, inside)
    assert e1["output_class_tokens"] == 50
    assert e1["cost_usd"] == pytest.approx((100 * price.input_usd_per_mtok + 50 * price.output_usd_per_mtok) / 1e6, abs=1e-8)
    # reasoning reported OUTSIDE completion_tokens (total covers it): output-class = total - prompt
    outside = usage_log.extract_counts(usage_log.numeric_leaves({"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 170, "completion_tokens_details": {"reasoning_tokens": 50}}))
    assert outside["unaccounted_tokens"] == 50
    e2 = usage_log.estimate_cost(c, GEMINI_MODEL, outside)
    assert e2["output_class_tokens"] == 70
    assert e2["cost_usd"] == pytest.approx((100 * 0.75 + 70 * 3.75) / 1e6, abs=1e-8)
    gem = usage_log.extract_counts(usage_log.numeric_leaves({"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 7, "totalTokenCount": 22}))
    assert gem == {"prompt_tokens": 10, "completion_tokens": 5, "thinking_tokens": 7, "total_tokens": 22, "unaccounted_tokens": 7}


def test_cost_uses_the_frozen_price_and_fx_and_is_labelled(tmp_path):
    c = cfg()
    e = usage_log.estimate_cost(c, GEMINI_MODEL, {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000, "thinking_tokens": None, "total_tokens": 2_000_000, "unaccounted_tokens": 0})
    assert e["cost_usd"] == pytest.approx(0.75 + 3.75) and e["cost_inr"] == pytest.approx((0.75 + 3.75) * 93.0431, abs=1e-4)
    assert e["cost_label"] == "locally computed, not Google-verified"
    assert usage_log.estimate_cost(c, "some-other-model", {"prompt_tokens": 1, "completion_tokens": 1, "thinking_tokens": None, "total_tokens": 2, "unaccounted_tokens": 0})["cost_usd"] is None


def test_attribution_comes_only_from_the_runner_registration(tmp_path, monkeypatch):
    up, lg = make(tmp_path, lambda r: httpx.Response(200, json=ok_body()), monkeypatch)
    call(up)                                                                   # sealed v4 runner never registers
    usage_log.register_run("exp-A", "BUG-002", "C1")
    call(up)
    usage_log.clear_run()
    call(up)
    a, b, c = lg.records()
    assert (a["experiment_id"], a["bug_id"], a["arm"], a["attribution"]) == (None, None, None, "unattributed")
    assert (b["experiment_id"], b["bug_id"], b["arm"], b["attribution"]) == ("exp-A", "BUG-002", "C1", "registered")
    assert c["attribution"] == "unattributed"
    # model-controlled text cannot set the identifiers: only register_run writes them
    up2, lg2 = make(tmp_path / "x", lambda r: httpx.Response(200, json={**ok_body(), "experiment_id": "evil", "arm": "C9"}), monkeypatch)
    call(up2)
    assert lg2.records()[0]["experiment_id"] is None and lg2.records()[0]["arm"] is None


def test_multiple_experiments_and_models_are_aggregated_without_mixing(tmp_path):
    lg = usage_log.UsageLogger(tmp_path / "u", cfg())
    for exp, arm, model, p, c in (("e1", "C0", GEMINI_MODEL, 100, 10), ("e1", "C1", GEMINI_MODEL, 200, 20), ("e2", "C0", "gemini-other", 300, 30)):
        usage_log.register_run(exp, "BUG-001", arm)
        lg.record(model=model, endpoint_type="x", usage={"prompt_tokens": p, "completion_tokens": c, "total_tokens": p + c}, latency_ms=1, status="ok")
    usage_log.clear_run()
    lg.record(model=GEMINI_MODEL, endpoint_type="x", usage=None, latency_ms=1, status="http_error", http_status=500)
    s = usage_log.summarize(lg.records())
    assert s["totals"]["requests"] == 4 and s["totals"]["ok"] == 3 and s["totals"]["failed"] == 1 and s["totals"]["prompt_tokens"] == 600
    assert s["by_experiment"]["e1"]["prompt_tokens"] == 300 and s["by_experiment"]["e2"]["prompt_tokens"] == 300 and s["by_experiment"]["unattributed"]["requests"] == 1
    assert s["by_arm"]["C0"]["requests"] == 2 and s["by_model"]["gemini-other"]["cost_usd"] is None      # unpriced model: null cost, not 0
    assert s["missing_metadata"]["experiment_id"] == 1
    only = report.filter_records(lg.records(), experiment="e1")
    assert len(only) == 2


def test_persistence_across_restarts_and_duplicate_ids(tmp_path):
    d = tmp_path / "u"
    lg = usage_log.UsageLogger(d, cfg())
    r1 = lg.record(model=GEMINI_MODEL, endpoint_type="x", usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}, latency_ms=1, status="ok", request_id="fixed-id")
    assert r1 and lg.record(model=GEMINI_MODEL, endpoint_type="x", usage=None, latency_ms=1, status="ok", request_id="fixed-id") is None    # duplicate in the same process
    lg2 = usage_log.UsageLogger(d, cfg())                                                                                                    # "restart"
    assert len(lg2.records()) == 1
    assert lg2.record(model=GEMINI_MODEL, endpoint_type="x", usage=None, latency_ms=1, status="ok", request_id="fixed-id") is None          # duplicate after restart
    lg2.record(model=GEMINI_MODEL, endpoint_type="x", usage=None, latency_ms=1, status="ok")
    assert len(usage_log.UsageLogger(d, cfg()).records()) == 2
    ids = [r["request_id"] for r in lg2.records()]
    assert len(ids) == len(set(ids))
    assert (d / "usage_summary.json").exists() and (d / "usage_summary.csv").exists()
    assert "locally computed, not Google-verified" in (d / "usage_summary.csv").read_text(encoding="utf-8")


def test_a_logging_failure_never_breaks_the_request(tmp_path, monkeypatch):
    class Broken(usage_log.UsageLogger):
        def record(self, **kw):
            raise OSError("disk full")
    up, _ = make(tmp_path, lambda r: httpx.Response(200, json=ok_body()), monkeypatch, logger=Broken(tmp_path / "b", cfg()))
    assert call(up)["choices"]


def test_logs_contain_no_secrets_prompts_or_completions(tmp_path, monkeypatch):
    seq = iter([httpx.Response(200, json=ok_body(100, 20, total=130, reasoning=10)), httpx.Response(401, json={"error": {"message": f"bad key {FAKE_KEY}", "status": "X"}})])
    up, lg = make(tmp_path, lambda r: next(seq), monkeypatch)
    usage_log.register_run("exp", "BUG-001", "C0")
    call(up)
    with pytest.raises(UpstreamHTTPError):
        call(up)
    blob = "\n".join(p.read_text(encoding="utf-8") for p in (tmp_path / "usage").iterdir())
    assert len(blob) > 100
    for forbidden in (FAKE_KEY, PROMPT, COMPLETION, "Authorization", "Bearer", "x-goog-api-key"):
        assert forbidden not in blob
    for pat in (r"AIza[0-9A-Za-z_-]{20,}", r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}", r"sk-[A-Za-z0-9]{20,}", r"GEMINI_API_KEY\s*[=:]\s*\S{8,}"):
        assert not re.search(pat, blob), pat
    assert set(lg.records()[0]) >= {"request_id", "experiment_id", "bug_id", "arm", "model", "ts", "endpoint_type", "usage_raw", "prompt_tokens", "completion_tokens", "thinking_tokens",
                                    "total_tokens", "unaccounted_tokens", "latency_ms", "status", "retry_number", "cost_usd", "cost_inr"}


def test_non_numeric_usage_values_are_dropped_from_the_raw_record():
    raw = usage_log.numeric_leaves({"prompt_tokens": 5, "note": "secret-ish text", "flag": True, "nested": {"n": 2, "s": "x"}, "arr": [1, 2]})
    assert raw == {"prompt_tokens": 5, "nested.n": 2}


def test_default_logging_is_off_for_injected_test_transports(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    up = GeminiUpstream(cfg(), GEMINI_MODEL, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=ok_body())))
    assert up._usage is None                                                    # existing tests must not write into the real logs directory


def test_report_cli_separates_historical_figures(tmp_path, capsys):
    lg = usage_log.UsageLogger(tmp_path / "u", cfg())
    lg.record(model=GEMINI_MODEL, endpoint_type="x", usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}, latency_ms=1, status="ok")
    led = tmp_path / "ledger.jsonl"
    led.write_text(json.dumps({"kind": "reconcile", "purpose": "ablation", "input_tokens": 999, "output_tokens": 111, "cost_usd": 0.5, "cost_inr": 46.5}) + "\n", encoding="utf-8")
    before = led.read_bytes()
    assert report.main(["--log-dir", str(tmp_path / "u"), "--ledger", str(led)]) == 0
    out = capsys.readouterr().out
    assert "requests 1" in out and "input (prompt) tokens      10" in out
    assert "pre-instrumentation; thinking tokens not recorded separately" in out and "input 999" in out
    assert "NOT included above, never mixed" in out
    assert led.read_bytes() == before                                           # historical ledger untouched
    assert report.main(["--log-dir", str(tmp_path / "u"), "--ledger", str(led), "--experiment", "nope"]) == 0
    assert "requests 0" in capsys.readouterr().out


def test_report_date_filters(tmp_path):
    recs = [{"ts_epoch": 1797724800.0, "experiment_id": "a"},       # 2026-12-20 00:00 UTC
            {"ts_epoch": 1797724800.0 + 86400 * 3, "experiment_id": "a"}]
    assert len(report.filter_records(recs, since="2026-12-21")) == 1
    assert len(report.filter_records(recs, until="2026-12-20")) == 1
    assert len(report.filter_records(recs, since="2026-12-20", until="2026-12-30")) == 2


def test_controlled_probe_dry_run_is_below_the_limit_and_refuses_without_approval(monkeypatch, capsys):
    from replaysmith.engine.budget import usage_probe
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    d = usage_probe.dry_run(ROOT)
    assert d["below_limit"] and d["worst_case_reservation_inr"] < 0.50 and d["key_present_in_this_process"] is False
    assert "REDACTED" in json.dumps(d["would_send"]) and "tools" not in d["would_send"]["body"]
    assert usage_probe.main(["--send"]) == 2                                   # no approval flag: nothing is sent
    assert "Refusing" in capsys.readouterr().err
    assert usage_probe.main(["--send", "--user-approved-in-chat"]) == 3        # approved flag but no key in the environment: NotConfigured, nothing sent
    monkeypatch.setattr(usage_probe, "MAX_TOKENS", 4000)                       # a reservation above the limit is refused before any key use
    with pytest.raises(SystemExit):
        usage_probe.send_once(ROOT)
