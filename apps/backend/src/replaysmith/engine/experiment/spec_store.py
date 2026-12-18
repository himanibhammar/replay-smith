"""Load a frozen C0/C1/C2 task package and verify its hash against the freeze BEFORE any model request."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path


class SpecHashMismatch(RuntimeError):
    pass


@dataclass
class Spec:
    bug: str
    arm: str
    task_message: str
    editable_files: list[str]
    content_hash: str


def spec_hash(arm: str, message: str, files: list[str]) -> str:
    """Same formula as RepairSpecificationBuilder.build."""
    return hashlib.sha256(json.dumps({"c": arm, "m": message, "f": sorted(files)}, sort_keys=True).encode("utf-8")).hexdigest()


def load_spec(spec_dir: Path, bug: str, arm: str, frozen_hash: str) -> Spec:
    d = json.loads((Path(spec_dir) / bug / f"{arm}.json").read_text(encoding="utf-8"))
    recomputed = spec_hash(arm, d["task_message"], d["editable_files"])
    if not (recomputed == d["content_hash"] == frozen_hash):
        raise SpecHashMismatch(f"{bug}/{arm}: stored {d['content_hash'][:12]} recomputed {recomputed[:12]} frozen {frozen_hash[:12]}")
    return Spec(bug, arm, d["task_message"], sorted(d["editable_files"]), recomputed)
