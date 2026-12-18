"""Frozen experiment configuration: read from the v3 freeze JSON, never from code constants (except the policy object itself)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from replaysmith.engine.experiment.policy import POLICY, canonical
from replaysmith.engine.validation.ground_truth import repo_root_from

DEFAULT_FREEZE = "docs/research/ablation_freeze_2026-12-18_v4.json"


@dataclass
class FrozenConfig:
    freeze: dict
    path: Path
    study: str = "primary"

    @classmethod
    def load(cls, path: Path | str | None = None, root: Path | None = None, study: str = "primary") -> "FrozenConfig":
        root = root or repo_root_from()
        p = Path(path) if path else root / DEFAULT_FREEZE
        fc = cls(json.loads(p.read_text(encoding="utf-8")), p, study)
        fc.study_cfg                                            # fail early on an unknown study label
        return fc

    # ---- study (plan-lock fields) ---------------------------------------------------------------------------
    @property
    def study_cfg(self) -> dict:
        studies = self.freeze["studies"]
        if self.study not in studies:
            raise KeyError(f"unknown study '{self.study}' (frozen studies: {sorted(studies)})")
        return studies[self.study]
    @property
    def study_label(self) -> str: return self.study_cfg["label"]
    @property
    def feedback_enabled(self) -> bool: return bool(self.study_cfg["feedback"])
    @property
    def purpose_tag(self) -> str: return self.study_cfg["purpose_tag"]
    @property
    def study_k(self) -> int: return int(self.study_cfg["k"])
    @property
    def study_arms(self) -> list[str]: return list(self.study_cfg["arms"])

    # ---- Aider / loop settings (frozen) ------------------------------------------------------------
    @property
    def edit_format(self) -> str: return self.freeze["aider"]["edit_format"]
    @property
    def map_tokens(self) -> int: return int(self.freeze["aider"]["map_tokens"])
    @property
    def aider_version(self) -> str: return self.freeze["aider"]["version"]
    @property
    def max_iterations(self) -> int: return int(self.study_cfg["max_iterations"])
    @property
    def max_requests_per_iteration(self) -> int: return int(self.freeze["aider"]["max_requests_per_iteration"])
    @property
    def iteration_timeout_s(self) -> float: return float(self.freeze["aider"]["iteration_timeout_s"])
    @property
    def attempt_limit_s(self) -> float: return float(self.freeze["attempt_wall_clock_limit_s"])
    @property
    def validation_mode(self) -> str: return self.freeze["validation_mode"]
    @property
    def seed(self) -> int: return int(self.freeze["run_order"]["seed"])
    @property
    def bugs(self) -> list[str]: return list(self.freeze["run_order"]["bugs"])
    @property
    def arms(self) -> list[str]: return self.study_arms
    @property
    def policy_sha256(self) -> str: return self.freeze["policy"]["sha256"]
    def spec_hash(self, bug: str, arm: str) -> str: return self.freeze["spec_packages"][f"{bug}/{arm}"]
    def heldout_sha256(self, bug: str) -> str: return self.freeze["heldout_suites_sha256"][bug]

    def config_hash(self) -> str:
        """Hash of everything that governs how an attempt runs (recorded in every attempt record)."""
        core = {"aider": self.freeze["aider"], "validation_mode": self.validation_mode, "policy": self.freeze["policy"],
                "run_order": self.freeze["run_order"], "attempt_limit_s": self.attempt_limit_s, "freeze_version": self.freeze["freeze_version"],
                "study": self.study, "study_cfg": self.study_cfg}
        return hashlib.sha256(canonical(core).encode("utf-8")).hexdigest()

    def policy_matches_code(self) -> bool:
        from replaysmith.engine.experiment.policy import policy_sha256
        return policy_sha256() == self.policy_sha256 and POLICY["studies"][self.study] == self.study_cfg


def ablation_budget_config():
    """Verified Gemini price entry (expires 2026-12-31) with the soft allocations of the pre-registered studies: `ablation` INR 140 for the
    primary study, `ablation_secondary` INR 30 for the exploratory iterative study, smoke 10, reserve 20 (total = the INR 200 cap, which
    and the 10 % safety margin are unchanged)."""
    from replaysmith.engine.budget.config import gemini_budget_config
    cfg = gemini_budget_config()
    cfg.allocations_inr = {"smoke": 10.0, "ablation": 140.0, "ablation_secondary": 30.0, "reserve": 20.0}
    return cfg


def worst_case_request_inr(cfg, model: str, thinking_reserve_tokens: int = 0, est_input_tokens: int = 16000) -> float:
    """Worst-case reservation of ONE request (same formula as BudgetManager)."""
    pr = POLICY["proxy"]
    price = cfg.price_for(model)
    think_price = price.thinking_usd_per_mtok if price.thinking_usd_per_mtok is not None else price.output_usd_per_mtok
    usd = (est_input_tokens * price.input_usd_per_mtok + pr["max_tokens_ceiling"] * price.output_usd_per_mtok + thinking_reserve_tokens * think_price) / 1e6
    return round(usd * cfg.fx.usd_to_inr, 6)


def worst_case_attempt_inr(cfg, model: str, thinking_reserve_tokens: int = 0, est_input_tokens: int = 16000, iterations: int = 1) -> float:
    """Upper bound for one attempt = iterations x worst-case request."""
    return round(worst_case_request_inr(cfg, model, thinking_reserve_tokens, est_input_tokens) * iterations, 6)


def study_attempts(study_cfg: dict, n_bugs: int = 3) -> int:
    return n_bugs * len(study_cfg["arms"]) * int(study_cfg["k"])


def cost_table(cfg, model: str, thinking_reserve_tokens: int = 1024, est_input_tokens: int = 16000, studies: dict | None = None) -> dict:
    """Worst-case plan cost per study, from the verified price entry, against that study's soft allocation and the cap."""
    studies = studies or POLICY["studies"]
    out = {}
    for name, sc in studies.items():
        per = worst_case_attempt_inr(cfg, model, thinking_reserve_tokens, est_input_tokens, sc["max_iterations"])
        n = study_attempts(sc)
        alloc = cfg.allocations_inr.get(sc["purpose_tag"])
        out[name] = {"label": sc["label"], "attempts": n, "requests_per_attempt_max": sc["max_iterations"], "per_attempt_inr": per,
                     "plan_worst_inr": round(per * n, 2), "allocation_inr": alloc, "fits_allocation": alloc is None or per * n <= alloc + 1e-9}
    out["_total"] = {"plan_worst_inr": round(sum(v["plan_worst_inr"] for k, v in out.items() if not k.startswith("_")), 2),
                     "cap_inr": cfg.project_cap_inr, "margin_inr": cfg.safety_margin_fraction * cfg.project_cap_inr}
    return out
