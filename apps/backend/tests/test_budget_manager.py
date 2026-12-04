"""Prompt 27A Task 2: budget ledger and manager (all prices here are synthetic TEST-ONLY values)."""

import json
import subprocess
import sys
from pathlib import Path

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

SRC = str(Path(__file__).resolve().parents[1] / "src")
TESTS = Path(__file__).resolve().parent


def _cfg(**kw) -> BudgetConfig:
    base = dict(
        prices={"test-model": ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=4.0, price_source_url="TEST-ONLY",
                                         verified_on="2000-01-01", status="VERIFIED")},
        fx=FxRate(usd_to_inr=100.0, source_url="TEST-ONLY", verified_on="2000-01-01", status="VERIFIED"),
    )
    base.update(kw)
    return BudgetConfig(**base)


def _mgr(tmp_path: Path, cfg=None, scrubber=None) -> BudgetManager:
    return BudgetManager(BudgetLedger(tmp_path / "b"), cfg or _cfg(), scrubber=scrubber)


def test_default_config_cap_and_allocations_and_unverified():
    c = default_budget_config()
    assert c.project_cap_inr == 200.0
    assert c.allocations_inr == {"smoke": 10.0, "initial_repair": 30.0, "iterative": 60.0, "final_demo": 50.0, "reserve": 50.0}
    assert sum(c.allocations_inr.values()) == 200.0
    assert not any(p.is_usable() for p in c.prices.values())
    assert not c.fx.is_usable()


def test_unverified_price_refused_before_any_reservation(tmp_path):
    m = BudgetManager(BudgetLedger(tmp_path / "b"), default_budget_config())
    a = m.authorize(provider="gemini", model="gemini-PLACEHOLDER", estimated_input_tokens=10, max_output_tokens=10)
    assert not a.ok and a.reason == "PRICE_UNVERIFIED"
    b = m.authorize(provider="gemini", model="never-heard-of-it", estimated_input_tokens=10, max_output_tokens=10)
    assert not b.ok and b.reason == "UNKNOWN_MODEL"
    assert m.ledger.state().reserve_count == 0 and m.ledger.state().spent_inr == 0


def test_unverified_fx_refused(tmp_path):
    m = _mgr(tmp_path, _cfg(fx=FxRate()))
    assert m.authorize(provider="p", model="test-model", estimated_input_tokens=1, max_output_tokens=1).reason == "FX_UNVERIFIED"


def test_reservation_and_reconcile_math(tmp_path):
    m = _mgr(tmp_path)
    a = m.authorize(provider="mock", model="test-model", estimated_input_tokens=1000, max_output_tokens=2000,
                    thinking_budget_tokens=500, purpose="smoke", request_id="r1", correlation_id="c1")
    # (1000*1 + 2000*4 + 500*4[thinking falls back to output price]) / 1e6 USD = 0.011 USD -> INR 1.1
    assert a.ok and a.reserved_inr == pytest.approx(1.1)
    st = m.ledger.state()
    assert st.reserved_inr == pytest.approx(1.1) and st.spent_inr == 0
    e = m.reconcile("r1", input_tokens=800, output_tokens=1000, thinking_tokens=0)
    assert e["cost_usd"] == pytest.approx(0.0048) and e["cost_inr"] == pytest.approx(0.48)
    st = m.ledger.state()
    assert st.reserved_inr == 0 and st.spent_inr == pytest.approx(0.48)
    assert e["cumulative_inr"] == pytest.approx(0.48)
    assert m.remaining_inr() == pytest.approx(200 - 0.48)


def test_ambiguous_failure_charges_full_reservation(tmp_path):
    m = _mgr(tmp_path)
    a = m.authorize(provider="mock", model="test-model", estimated_input_tokens=1000, max_output_tokens=2000, request_id="r1")
    e = m.reconcile("r1", input_tokens=0, output_tokens=0, outcome="UPSTREAM_TIMEOUT", ambiguous_failure=True)
    assert e["cost_inr"] == pytest.approx(a.reserved_inr) and e["usage_estimated"] is True


def test_release_unsent_costs_nothing(tmp_path):
    m = _mgr(tmp_path)
    m.authorize(provider="mock", model="test-model", estimated_input_tokens=1000, max_output_tokens=2000, request_id="r1")
    m.release("r1")
    st = m.ledger.state()
    assert st.spent_inr == 0 and st.reserved_inr == 0 and not st.open_reservations


def test_project_cap_with_safety_margin_enforced(tmp_path):
    m = _mgr(tmp_path, _cfg(allocations_inr={"x": 10_000.0}))
    # usable = 200 - 10% * 200 = 180. 1.8M output tokens at $4/M * 100 = INR 720 -> denied
    assert m.authorize(provider="p", model="test-model", estimated_input_tokens=0, max_output_tokens=1_800_000, purpose="x").reason == "PROJECT_CAP_EXCEEDED"
    # INR 180 exactly (450k output tokens) is allowed; a further INR 0.4 is not
    ok = m.authorize(provider="p", model="test-model", estimated_input_tokens=0, max_output_tokens=450_000, purpose="x", request_id="big")
    assert ok.ok and ok.reserved_inr == pytest.approx(180.0)
    assert m.authorize(provider="p", model="test-model", estimated_input_tokens=0, max_output_tokens=1000, purpose="x").reason == "PROJECT_CAP_EXCEEDED"
    m.reconcile("big", input_tokens=0, output_tokens=450_000)
    assert m.ledger.state().spent_inr <= 200.0


def test_purpose_soft_cap_and_unknown_purpose(tmp_path):
    m = _mgr(tmp_path)  # smoke allocation = INR 10
    # reserve INR 12 (30k output tokens): over smoke soft cap, under project cap
    assert m.authorize(provider="p", model="test-model", estimated_input_tokens=0, max_output_tokens=30_000, purpose="smoke").reason == "PURPOSE_CAP_EXCEEDED"
    assert m.authorize(provider="p", model="test-model", estimated_input_tokens=0, max_output_tokens=30_000, purpose="smoke", allow_purpose_overrun=True).ok
    assert m.authorize(provider="p", model="test-model", estimated_input_tokens=1, max_output_tokens=1, purpose="bogus").reason == "UNKNOWN_PURPOSE"


def test_concurrent_processes_cannot_overspend(tmp_path):
    d = str(tmp_path / "conc")
    procs = [subprocess.Popen([sys.executable, str(TESTS / "_budget_worker.py"), d, "20", f"w{i}", SRC],
                              stdout=subprocess.PIPE, text=True) for i in range(4)]
    approved = sum(int(p.communicate(timeout=120)[0].strip()) for p in procs)
    st = BudgetLedger(d).state()
    # each cycle costs INR 5.0, usable budget is INR 180 -> exactly 36 approvals across all processes
    assert approved == 36
    assert st.spent_inr == pytest.approx(180.0) and st.reserved_inr == 0
    assert st.spent_inr <= 200.0


def test_crash_safety_truncated_line_and_corrupt_total(tmp_path):
    m = _mgr(tmp_path)
    m.authorize(provider="p", model="test-model", estimated_input_tokens=1000, max_output_tokens=1000, request_id="r1")
    m.reconcile("r1", input_tokens=1000, output_tokens=1000)
    spent = m.ledger.state().spent_inr
    with open(m.ledger.ledger_path, "ab") as f:
        f.write(b'{"kind": "reconcile", "request_id": "rX", "cost_inr": 99')  # crash mid-write, no newline
    m.ledger.total_path.write_text("{corrupt", encoding="utf-8")
    assert m.ledger.state().spent_inr == spent  # partial line ignored, total rebuilt from ledger
    a = m.authorize(provider="p", model="test-model", estimated_input_tokens=1, max_output_tokens=1, request_id="r2")
    assert a.ok
    lines = m.ledger.ledger_path.read_bytes().split(b"\n")
    assert any(l.startswith(b'{"kind": "reconcile", "request_id": "rX"') for l in lines)  # preserved, isolated
    assert json.loads(m.ledger.total_path.read_text())["entries"] >= 3


def test_open_reservation_after_crash_stays_reserved(tmp_path):
    m = _mgr(tmp_path)
    m.authorize(provider="p", model="test-model", estimated_input_tokens=0, max_output_tokens=100_000, request_id="r1", purpose="reserve")
    m2 = BudgetManager(BudgetLedger(tmp_path / "b"), _cfg())  # fresh process view
    assert m2.ledger.state().reserved_inr == pytest.approx(40.0)


def test_no_secret_or_prompt_in_ledger(tmp_path):
    secret = "AIzaSyFAKE_KEY_FOR_TEST_0123456789abc"
    scr = SecretScrubber([secret])
    m = _mgr(tmp_path, scrubber=scr)
    m.authorize(provider="p", model=f"weird-{secret}", estimated_input_tokens=1, max_output_tokens=1, correlation_id=f"c-{secret}")
    a = m.authorize(provider="p", model="test-model", estimated_input_tokens=1, max_output_tokens=1, prompt_sha256="ab" * 32,
                    request_id="r9")
    m.reconcile(a.request_id, input_tokens=1, output_tokens=1)
    blob = m.ledger.ledger_path.read_text(encoding="utf-8") + m.ledger.total_path.read_text(encoding="utf-8")
    assert secret not in blob
    assert "prompt\"" not in blob and "messages" not in blob  # counts and hashes only
