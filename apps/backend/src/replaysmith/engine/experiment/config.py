"""Frozen experiment configuration: read from the v3 freeze JSON, never from code constants (except the policy object itself)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from replaysmith.engine.experiment.policy import POLICY, canonical
from replaysmith.engine.validation.ground_truth import repo_root_from

DEFAULT_FREEZE = "docs/research/ablation_freeze_2026-12-18_v3.json"


@dataclass
class FrozenConfig:
    freeze: dict
    path: Path

    @classmethod
    def load(cls, path: Path | str | None = None, root: Path | None = None) -> "FrozenConfig":
        root = root or repo_root_from()
        p = Path(path) if path else root / DEFAULT_FREEZE
        return cls(json.loads(p.read_text(encoding="utf-8")), p)

    # ---- Aider / loop settings (frozen) ------------------------------------------------------------
    @property
    def edit_format(self) -> str: return self.freeze["aider"]["edit_format"]
    @property
    def map_tokens(self) -> int: return int(self.freeze["aider"]["map_tokens"])
    @property
    def aider_version(self) -> str: return self.freeze["aider"]["version"]
    @property
    def max_iterations(self) -> int: return int(self.freeze["aider"]["max_iterations"])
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
    def arms(self) -> list[str]: return list(self.freeze["run_order"]["arms"])
    @property
    def policy_sha256(self) -> str: return self.freeze["policy"]["sha256"]
    def spec_hash(self, bug: str, arm: str) -> str: return self.freeze["spec_packages"][f"{bug}/{arm}"]
    def heldout_sha256(self, bug: str) -> str: return self.freeze["heldout_suites_sha256"][bug]

    def config_hash(self) -> str:
        """Hash of everything that governs how an attempt runs (recorded in every attempt record)."""
        core = {"aider": self.freeze["aider"], "validation_mode": self.validation_mode, "policy": self.freeze["policy"],
                "run_order": self.freeze["run_order"], "attempt_limit_s": self.attempt_limit_s, "freeze_version": self.freeze["freeze_version"]}
        return hashlib.sha256(canonical(core).encode("utf-8")).hexdigest()

    def policy_matches_code(self) -> bool:
        from replaysmith.engine.experiment.policy import policy_sha256
        return policy_sha256() == self.policy_sha256 and POLICY["max_iterations"] == self.max_iterations
