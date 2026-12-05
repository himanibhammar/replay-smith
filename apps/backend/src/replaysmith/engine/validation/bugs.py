"""Registry of seeded DemoShop defects used for independent validation.

All three bugs are in the SAME application (DemoShop); nothing here supports a generic-application claim.
Evaluator-only artifacts (held-out suites, ground-truth fixes) are resolved from the ground-truth area
and are never copied into an agent workspace.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from replaysmith.engine.validation.ground_truth import ground_truth_dir, repo_root_from


@dataclass(frozen=True)
class BugSpec:
    bug_id: str
    title: str
    defect_class: str
    runtime_flag: bool                 # True: bug is a BUG_MODE switch (BUG-001); False: bug lives in an injected patch
    inject_patch: Optional[str]        # repo-relative, tracked (describes the defect, like BUG_CATALOG for BUG-001)
    har: str                           # repo-relative, tracked
    defect_file: str                   # path inside the workspace


BUGS = {
    "BUG-001": BugSpec("BUG-001", "Fixed-amount coupon treated as percentage", "arithmetic / business-rule calculation",
                       True, None, "apps/backend/tests/fixtures/har/demoshop_coupon_benchmark.har",
                       "src/demo_shop/services/checkout_service.py"),
    "BUG-002": BugSpec("BUG-002", "Off-by-one: last available unit cannot be added to cart", "boundary condition / input validation",
                       False, "demo-shop/benchmarks/injected/BUG_002_inject.patch",
                       "apps/backend/tests/fixtures/har/demoshop_bug002_last_unit.har", "src/demo_shop/services/cart_service.py"),
    "BUG-003": BugSpec("BUG-003", "Checkout deducts purchased quantity twice from stock", "stateful side-effect / data integrity",
                       False, "demo-shop/benchmarks/injected/BUG_003_inject.patch",
                       "apps/backend/tests/fixtures/har/demoshop_bug003_stock_double_deduct.har",
                       "src/demo_shop/services/checkout_service.py"),
}


def heldout_file(bug_id: str, repo_root: Optional[Path] = None) -> Optional[Path]:
    """Evaluator-side held-out suite, or None when the ground-truth area is absent."""
    d = ground_truth_dir(repo_root or repo_root_from()) / bug_id / "heldout"
    found = sorted(d.glob("test_heldout_*.py")) if d.is_dir() else []
    return found[0] if found else None
