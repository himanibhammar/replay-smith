"""Prompt 41, 3.0: leak audit over the golden bundles and every demo API endpoint. Patterns are derived at test time from the evaluator-side directories (see test_ui_leak_audit).

Exception, by design and stated here: the repair agent's own PATCH (artifact 'patch') is the model's output. It may coincide with the reference fix, so it is checked for keys, user paths,
benchmark markers and held-out symbols, served on the loopback interface only, flagged local_only, and never part of a bundle, snapshot or export. Everything else is scanned for ALL classes."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from replaysmith.workspace_api import demo_api
from replaysmith.workspace_api.app import create_app
from replaysmith.workspace_api.config import ROOT

from test_ui_leak_audit import scan, fix_lines, annotation_texts, secrets_from_fixture, heldout_markers   # noqa: F401  (ctx fixture is rebuilt below)

GOLDEN = ROOT / "storage" / "research" / "demo" / "golden"


@pytest.fixture(scope="module")
def ctx():
    c = dict(fix=fix_lines(), annot=annotation_texts(), secrets=secrets_from_fixture())
    c["h_names"], c["h_funcs"], c["h_asserts"] = heldout_markers()
    assert len(c["fix"]) >= 4 and len(c["h_funcs"]) >= 10, {k: len(v) for k, v in c.items()}
    return c


def _responses(tmp_path):
    api = TestClient(create_app(tmp_path / "runs", demo_dir=tmp_path / "demo"))
    got, ids = [], []
    for sid in ("hb002", "hb004"):
        r = api.post("/api/ui/demo/runs", json={"scenario": sid, "mode": "stored"})
        assert r.status_code == 201
        ids.append(r.json()["id"])
    got.append(("GET /api/ui/demo/scenarios", api.get("/api/ui/demo/scenarios").text))
    got.append(("GET /api/ui/demo/preflight", api.get("/api/ui/demo/preflight").text))
    got.append(("GET /api/ui/demo/runs", api.get("/api/ui/demo/runs").text))
    patches = []
    for rid in ids:
        got.append((f"GET /api/ui/demo/runs/{rid}", api.get(f"/api/ui/demo/runs/{rid}").text))
        for n in demo_api.ARTIFACTS:
            a = api.get(f"/api/ui/demo/runs/{rid}/artifact/{n}")
            assert a.status_code == 200, (n, a.status_code)
            (patches if n == "patch" else got).append((f"GET /api/ui/demo/runs/{rid}/artifact/{n}", a.text))
    # the run directories themselves hold the artifacts a presenter could open: scan the text files too
    files = [(f"run-file/{p.relative_to(tmp_path / 'demo').as_posix()}", p.read_text(encoding="utf-8", errors="replace"))
             for p in sorted((tmp_path / "demo").rglob("*")) if p.is_file() and p.suffix in (".json", ".jsonl", ".md", ".txt", ".py") and p.stat().st_size < 3_000_000
             and not p.name.endswith("patch.diff")]
    return got, patches, files


def test_golden_bundles_and_every_demo_endpoint_are_free_of_evaluator_material_and_secrets(tmp_path, ctx):
    got, patches, files = _responses(tmp_path)
    bundles = [(f"bundle/{p.name}", p.read_text(encoding="utf-8")) for p in sorted(GOLDEN.glob("*.json"))]
    assert len(bundles) >= 4 and {"hb002.real.golden.json", "hb004.real.golden.json"} <= {b[0].split("/")[1] for b in bundles}
    findings = []
    for label, text in got + files + bundles:
        findings += scan(text, label, ctx)
    # patches: every class except the line overlap with the reference fix (see the module docstring)
    for label, text in patches:
        findings += [f for f in scan(text, label, ctx) if not f[0].startswith("a:")]
    print(f"\n{'surface':36}{'scanned':>9}{'findings':>10}")
    for nm, grp in (("demo API responses", got), ("demo patch responses (local only)", patches), ("demo run files", files), ("golden bundles", bundles)):
        print(f"{nm:36}{len(grp):>9}{sum(1 for f in findings if f[1].startswith(tuple(l.split('/')[0] for l, _ in grp[:1])) ):>10}")
    for f in findings[:30]:
        print("FINDING", f)
    assert not findings, f"{len(findings)} findings; first: {findings[:5]}"


def test_a_patch_leak_in_a_bundle_would_be_caught(ctx):
    """Guard against a vacuous audit: a bundle that carried a fix line or a key would fail."""
    line = max((l for l in ctx["fix"] if '"' not in l and "\\" not in l), key=len)          # deterministic (a set has no order) and JSON-safe (json.dumps escapes quotes)
    assert any(f[0].startswith("a:") for f in scan(json.dumps({"x": line}), "bundle/x", ctx))
    assert any(f[0].startswith("d:") for f in scan('{"k": "AIzaSyFAKE_0123456789abcdefghijk"}', "bundle/y", ctx))


def test_no_bundle_or_response_contains_a_diff_body(tmp_path):
    got, _patches, _files = _responses(tmp_path)
    for p in sorted(GOLDEN.glob("*.json")):
        t = p.read_text(encoding="utf-8")
        assert "diff --git" not in t and not re.search(r"^[+-]{3} [ab]/", t, re.M), p.name
    for label, text in got:
        assert "diff --git" not in text, label
