"""Subprocess worker for the budget concurrency test: tries N authorize+reconcile cycles, prints approvals."""
import sys

sys.path.insert(0, sys.argv[4])
from replaysmith.engine.budget import BudgetConfig, BudgetLedger, BudgetManager, FxRate, ModelPrice  # noqa: E402

ledger_dir, n, tag = sys.argv[1], int(sys.argv[2]), sys.argv[3]
cfg = BudgetConfig(
    allocations_inr={"x": 10_000.0},
    prices={"test-model": ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=1.0, price_source_url="TEST-ONLY", verified_on="2000-01-01", status="VERIFIED")},
    fx=FxRate(usd_to_inr=100.0, source_url="TEST-ONLY", verified_on="2000-01-01", status="VERIFIED"),
)
mgr = BudgetManager(BudgetLedger(ledger_dir), cfg)
approved = 0
for i in range(n):
    # worst-case reserve = 50_000 tokens * $1/M * 100 = INR 5.0
    a = mgr.authorize(provider="mock", model="test-model", estimated_input_tokens=25_000, max_output_tokens=25_000,
                      purpose="x", request_id=f"{tag}-{i}")
    if a.ok:
        approved += 1
        mgr.reconcile(a.request_id, input_tokens=25_000, output_tokens=25_000)
print(approved)
