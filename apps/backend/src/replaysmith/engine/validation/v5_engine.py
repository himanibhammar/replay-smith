"""ValidationEngine that scores v5 candidates against the ``demo-shop-l`` baseline.

A thin subclass: only the baseline workspace construction differs; every stage (inspection, static checks, visible test,
existing suite, failure reproduction, held-out suite, secret scan) is the unchanged v4 engine code, host or Docker mode.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from replaysmith.engine.validation import secret_scan
from replaysmith.engine.validation.engine import ValidationEngine
from replaysmith.engine.validation.v5_workspace import build_v5_workspace


class V5ValidationEngine(ValidationEngine):
    def _pristine(self) -> Path:
        if self._base is None:
            self._base = Path(tempfile.mkdtemp(prefix="ve5_base_")) / "w"
            inj = (self.root / self.bug.inject_patch) if self.bug.inject_patch else None
            build_v5_workspace(self._base, self.root, bug_patch=inj, bug_id=self.bug.bug_id)
            self._baseline_secrets = {(f.where, f.rule) for f in secret_scan.scan_tree(self._base)}
        return self._base


from replaysmith.engine.experiment.checks import AgentVisibleChecker                  # noqa: E402
from replaysmith.engine.validation.v5_registry import heldout_file_v5, visible_test_file    # noqa: E402


class V5AgentVisibleChecker(AgentVisibleChecker):
    """Agent-visible checks (never the held-out suite) against the demo-shop-l baseline."""

    def _base(self) -> Path:
        if self._pristine is None:
            self._pristine = Path(tempfile.mkdtemp(prefix="avc5_base_")) / "w"
            inj = (self.root / self.bug.inject_patch) if self.bug.inject_patch else None
            build_v5_workspace(self._pristine, self.root, bug_patch=inj, bug_id=self.bug.bug_id)
            self._baseline_secrets = {(f.where, f.rule) for f in secret_scan.scan_tree(self._pristine)}
        return self._pristine
