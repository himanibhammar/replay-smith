"""v5 harder-bug candidates (HB-001..HB-004) on the derived reference app ``demo-shop-l``.

Additive: nothing here edits the v4 registry (``bugs.py``). The candidates reuse the existing ``BugSpec`` shape so the
unchanged ValidationEngine can score them; only the workspace they are built from differs (see ``v5_engine``).
Authored evaluator-side by the coding agent on 2026-12-20 (no model involved); see docs/research/PREREG_v5.md for the
author-bias disclosure. Evaluator-only material (reference fixes, wrong patches, held-out suites) lives in
``storage/benchmarks/ground_truth_v5/`` and is never copied into an agent workspace.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional, Tuple

from replaysmith.engine.validation.bugs import BugSpec
from replaysmith.engine.validation.ground_truth import repo_root_from

APP_DIR = "demo-shop-l"
GROUND_TRUTH_V5_REL = Path("storage") / "benchmarks" / "ground_truth_v5"
_S = "src/demo_shop/"

V5_BUGS: Dict[str, BugSpec] = {
    "HB-001": BugSpec("HB-001", "Coupon survives a cart edit that drops the cart below its minimum", "stale state across cart and checkout",
                      False, f"{APP_DIR}/benchmarks/injected/HB_001_inject.patch", "apps/backend/tests/fixtures/har/demoshopl_hb001.har",
                      _S + "services/cart_service.py"),
    "HB-002": BugSpec("HB-002", "Stock is only partly restored when an order is cancelled", "state side effect across order and inventory",
                      False, f"{APP_DIR}/benchmarks/injected/HB_002_inject.patch", "apps/backend/tests/fixtures/har/demoshopl_hb002.har",
                      _S + "services/cancellation_service.py"),
    "HB-003": BugSpec("HB-003", "Ledger imbalance when a discount or tax does not divide evenly", "rounding boundary / integrity check",
                      False, f"{APP_DIR}/benchmarks/injected/HB_003_inject.patch", "apps/backend/tests/fixtures/har/demoshopl_hb003.har",
                      _S + "services/pricing_service.py"),
    "HB-004": BugSpec("HB-004", "Cart is not carried over to the new session when a token is refreshed", "session ownership after token refresh",
                      False, f"{APP_DIR}/benchmarks/injected/HB_004_inject.patch", "apps/backend/tests/fixtures/har/demoshopl_hb004.har",
                      _S + "services/session_service.py"),
}

# Files given to Aider per bug: the defect files plus >= 3 plausible non-defective neighbours (identical across arms).
EDITABLE_FILES: Dict[str, Tuple[str, ...]] = {
    "HB-001": (_S + "services/cart_service.py", _S + "services/coupon_rules.py",
               _S + "services/coupon_service.py", _S + "services/pricing_service.py", _S + "services/checkout_service.py", _S + "repositories/cart_repo.py"),
    "HB-002": (_S + "services/cancellation_service.py", _S + "services/inventory_service.py",
               _S + "services/returns_service.py", _S + "services/checkout_service.py", _S + "services/audit_service.py", _S + "api/routes/orders.py"),
    "HB-003": (_S + "services/pricing_service.py", _S + "services/tax_service.py",
               _S + "services/money.py", _S + "services/checkout_service.py", _S + "services/shipping_service.py", _S + "services/coupon_service.py"),
    "HB-004": (_S + "services/session_service.py", _S + "repositories/cart_repo.py",
               _S + "services/auth_service.py", _S + "services/cart_service.py", _S + "services/checkout_service.py", _S + "api/dependencies.py"),
}
DEFECT_FILES: Dict[str, Tuple[str, ...]] = {
    "HB-001": (_S + "services/cart_service.py", _S + "services/coupon_rules.py"),
    "HB-002": (_S + "services/cancellation_service.py", _S + "services/inventory_service.py"),
    "HB-003": (_S + "services/pricing_service.py", _S + "services/tax_service.py"),
    "HB-004": (_S + "services/session_service.py", _S + "repositories/cart_repo.py"),
}


def ground_truth_v5_dir(repo_root: Optional[Path] = None) -> Path:
    return (repo_root or repo_root_from()) / GROUND_TRUTH_V5_REL


def visible_test_file(bug_id: str, repo_root: Optional[Path] = None) -> Optional[Path]:
    d = ground_truth_v5_dir(repo_root) / bug_id / "visible"
    found = sorted(d.glob("test_visible_*.py")) if d.is_dir() else []
    return found[0] if found else None


def heldout_file_v5(bug_id: str, repo_root: Optional[Path] = None) -> Optional[Path]:
    d = ground_truth_v5_dir(repo_root) / bug_id / "heldout"
    found = sorted(d.glob("test_heldout_*.py")) if d.is_dir() else []
    return found[0] if found else None


def reference_fix(bug_id: str, repo_root: Optional[Path] = None) -> Path:
    return ground_truth_v5_dir(repo_root) / bug_id / "fix.patch"


def wrong_patches(bug_id: str, repo_root: Optional[Path] = None) -> list:
    d = ground_truth_v5_dir(repo_root) / bug_id / "patches"
    return sorted(d.glob("wrong_*.patch")) if d.is_dir() else []
