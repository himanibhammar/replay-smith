"""Sanitized golden bundles: what a demo may replay as STORED RESULT.

A bundle holds counts, hashes, verdicts, the evidence package text the agent was given, a timeline, and a patch SUMMARY (files, +/- counts, hash).
It never holds held-out tests, ground-truth fix text, a key, or an absolute path containing a user name. The patch diff itself is kept in a private,
git-ignored sidecar (``storage/demo/golden_private/``) and only for ``origin: real``: a model patch that happens to equal the evaluator-side reference
fix would trip the UI leak audit, and a MOCK patch IS the reference fix, so a mock bundle never carries a diff at all.

Stored results are loaded as STORED RESULT (origin real) or MOCK (origin mock); they are never presented as a live run."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Iterable, Optional

from replaysmith.demo.events import scrub
from replaysmith.engine.validation.ground_truth import repo_root_from

FORMAT = "replaysmith-golden-bundle/1"
GOLDEN_REL = Path("storage") / "research" / "demo" / "golden"
PRIVATE_REL = Path("storage") / "demo" / "golden_private"
ORIGINS = ("real", "mock")
_PATH_LEAK = re.compile(r"[A-Za-z]:\\\\?Users\\\\?|/Users/|/home/", re.I)


class BundleError(ValueError):
    pass


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def bundle_sha256(bundle: dict) -> str:
    return hashlib.sha256(canonical({k: v for k, v in bundle.items() if k != "bundle_sha256"}).encode("utf-8")).hexdigest()


def patch_summary(diff: str, keep_diff: bool, withheld_reason: str = "") -> dict:
    files, added, removed = [], 0, 0
    for ln in diff.splitlines():
        if ln.startswith("+++ b/"):
            files.append(ln[6:].strip())
        elif ln.startswith("+") and not ln.startswith("+++"):
            added += 1
        elif ln.startswith("-") and not ln.startswith("---"):
            removed += 1
    return {"files": files, "added": added, "removed": removed, "sha256": hashlib.sha256(diff.encode("utf-8")).hexdigest() if diff else None,
            "diff_available": bool(keep_diff and diff), "withheld_reason": "" if keep_diff else withheld_reason}


def assert_bundle_clean(bundle: dict, root: Path) -> None:
    """Refuse a bundle that carries a key-like string, a user-profile path, ground-truth fix lines or held-out symbols (derived at run time from the evaluator-side data)."""
    from replaysmith.engine.repair.spec_builder_v5 import scan_leaks_v5
    text = json.dumps({k: v for k, v in bundle.items() if k != "bundle_sha256"}, ensure_ascii=False)
    if scrub(text) != text or _PATH_LEAK.search(text):
        raise BundleError("bundle contains a key-like string or an absolute user path")
    # the benchmark identifier is metadata here (a bundle is not an agent package), so the identifier fields are excluded from the scan; everything else is scanned
    scanned = json.dumps({k: v for k, v in bundle.items() if k not in ("bundle_sha256", "bug", "source_run")}, ensure_ascii=False)
    leaks = scan_leaks_v5(scanned, repo_root_from())
    if leaks:
        raise BundleError(f"bundle failed the leak scan ({len(leaks)} finding(s))")
    if bundle.get("origin") == "mock" and bundle.get("patch_summary", {}).get("diff_available"):
        raise BundleError("a mock bundle must not carry a diff (it would be the evaluator-side reference fix)")


def seal(bundle: dict) -> dict:
    out = dict(bundle)
    out["format"] = FORMAT
    out["bundle_sha256"] = bundle_sha256(out)
    return out


def path_for(root: Path, scenario: str, origin: str) -> Path:
    if origin not in ORIGINS or not re.fullmatch(r"[a-z0-9]{3,12}", scenario):
        raise BundleError("bad scenario or origin")
    return Path(root) / GOLDEN_REL / f"{scenario}.{origin}.golden.json"


def save(root: Path, bundle: dict, private_diff: Optional[str] = None) -> Path:
    assert_bundle_clean(bundle, root)
    sealed = seal(bundle)
    p = path_for(root, sealed["scenario"], sealed["origin"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sealed, indent=1, ensure_ascii=False), encoding="utf-8")
    if private_diff is not None and sealed["origin"] == "real":
        d = Path(root) / PRIVATE_REL
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{sealed['scenario']}.diff").write_text(private_diff, encoding="utf-8")
    return p


def load(root: Path, scenario: str, prefer: Iterable[str] = ORIGINS) -> dict:
    """Load the preferred bundle (real first, then mock), verifying its hash. Raises BundleError when none exists or the hash does not match."""
    for origin in prefer:
        p = path_for(root, scenario, origin)
        if p.is_file():
            b = json.loads(p.read_text(encoding="utf-8"))
            if b.get("format") != FORMAT or b.get("bundle_sha256") != bundle_sha256(b):
                raise BundleError(f"bundle {p.name} failed its integrity check")
            return b
    raise BundleError(f"no golden bundle for scenario '{scenario}'")


def private_diff(root: Path, scenario: str) -> Optional[str]:
    p = Path(root) / PRIVATE_REL / f"{scenario}.diff"
    return p.read_text(encoding="utf-8") if p.is_file() else None
