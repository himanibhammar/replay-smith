"""Prompt 34: automated leak audit of everything the UI can show or export.

Patterns are DERIVED at test time from the evaluator-side directories (ground-truth patches, held-out tests, injection patches and sources, the fixture HAR); none are copied into this file.
Every GET route is fetched for every analysis id (stored BUG-001/2/3 and a live run), the POST validators are exercised with the fixture HAR, every report is exported (JSON and Markdown),
and every checked-in snapshot data file (and the built static snapshot site when it exists) is scanned. The table of what was scanned is printed (run with -s)."""
import ast
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from replaysmith.workspace_api import lab_views
from replaysmith.workspace_api.app import create_app
from replaysmith.workspace_api.config import ROOT

from test_workspace_api import CANON, ISSUE, NOREPLAY, _live_run, upload

GT_DIRS = [ROOT / "storage/benchmarks/ground_truth", ROOT / "storage/benchmarks/ground_truth_taskboard", ROOT / "storage/benchmarks/ground_truth_v5"]   # v5 added (Prompt 38)
SNAP = ROOT / "frontend/public/snapshot"
SITE = ROOT / "frontend/.next-snapshot"
MIN_LEN = 28

TOKEN_PATTERNS = {
    "google api key": re.compile(r"AIza[0-9A-Za-z_\-]{10,}"), "github token": re.compile(r"\bghp_[0-9A-Za-z]{10,}"), "github fine-grained token": re.compile(r"github_pat_[0-9A-Za-z_]{10,}"),
    "sk- key": re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "bearer token": re.compile(r"Bearer\s+[A-Za-z0-9._~+/=\-]{20,}"), "env key with a value": re.compile(r"(GEMINI_API_KEY|GITHUB_TOKEN)\s*=\s*['\"]?[^\s'\"<>]{6,}"),
}
HOST_PATH = re.compile(r"[A-Za-z]:(?:\\\\|\\|/)(?:Users|data|Windows|Program)|/Users/[A-Za-z]|/home/[a-z]")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def agent_visible_lines() -> set[str]:
    """Normalised lines of the application sources and tests an agent workspace contains by design; text that is already there is not evaluator-only."""
    out = set()
    for root in (ROOT / "demo-shop/src", ROOT / "demo-shop/tests", ROOT / "taskboard-app/src", ROOT / "taskboard-app/tests", ROOT / "demo-shop-l/src", ROOT / "demo-shop-l/tests"):
        for f in root.rglob("*.py"):
            out |= {_norm(l) for l in f.read_text(encoding="utf-8", errors="replace").splitlines()}
    return out


def fix_lines() -> set[str]:
    """Added lines of every evaluator-side patch (the correct fix and the wrong candidates) that are NOT already present in the agent-visible sources: the repair text a UI must never show."""
    visible = agent_visible_lines()
    out = set()
    for gt in GT_DIRS:
        for p in gt.rglob("*.patch"):
            for l in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if l.startswith("+") and not l.startswith("+++") and len(_norm(l[1:])) >= MIN_LEN and _norm(l[1:]) not in visible:
                    out.add(_norm(l[1:]))
    return out


def heldout_markers() -> tuple[set[str], set[str], set[str]]:
    names, funcs, asserts = set(), set(), set()
    for gt in GT_DIRS:
        for f in gt.rglob("heldout/*.py"):
            names.add(f.name)
            src = f.read_text(encoding="utf-8")
            for n in ast.walk(ast.parse(src)):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_"):
                    funcs.add(n.name)
            asserts |= {_norm(l) for l in src.splitlines() if l.strip().startswith("assert ") and len(_norm(l)) >= MIN_LEN}
    return names, funcs, asserts


def annotation_texts() -> set[str]:
    """Comment lines that explain the seeded bugs: from the injection patches, and from any source comment the UI's own matcher or a continuation would hide."""
    out = set()
    pats = list((ROOT / "demo-shop/benchmarks/injected").glob("*.patch")) + list((ROOT / "taskboard-app/benchmarks/injected").glob("*.patch")) + list((ROOT / "demo-shop-l/benchmarks/injected").glob("*.patch"))
    for p in pats:
        for l in p.read_text(encoding="utf-8", errors="replace").splitlines():
            body = l[1:].strip()
            if l[:1] in "+-" and body.startswith("#") and len(body) >= 24:
                out.add(_norm(body.lstrip("# ")))
    for root in (ROOT / "demo-shop/src", ROOT / "taskboard-app/src"):
        for f in root.rglob("*.py"):
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            for raw, hidden in zip(lines, lab_views.hide_seeded_lines(lines)):
                if raw != hidden and raw.strip().startswith("#") and len(raw.strip()) >= 24:
                    out.add(_norm(raw.strip().lstrip("# ")))
    return {a for a in out if len(a) >= 20 and len(re.findall(r"[A-Za-z]{3,}", a)) >= 3}          # prose, not separator lines


def secrets_from_fixture() -> set[str]:
    """Raw credential-bearing values in the fixture HAR (cookies, authorization, set-cookie, passwords, tokens in login responses)."""
    har = json.loads(CANON)
    vals = set()
    for e in har["log"]["entries"]:
        for sec in ("request", "response"):
            for h in e[sec].get("headers", []):
                if h["name"].lower() in ("cookie", "authorization", "set-cookie", "x-api-key", "x-auth-token"):
                    v = h["value"]
                    vals.add(v)
                    vals.add(re.sub(r"^(Bearer|Basic)\s+", "", v))
            for c in e[sec].get("cookies", []):
                vals.add(c.get("value", ""))
        txt = (e["request"].get("postData") or {}).get("text") or ""
        for body in (txt, (e["response"].get("content") or {}).get("text") or ""):
            try:
                j = json.loads(body)
            except Exception:
                continue
            stack = [j]
            while stack:
                x = stack.pop()
                if isinstance(x, dict):
                    for k, v in x.items():
                        if isinstance(v, str) and len(v) >= 8 and re.search(r"password|access_token|refresh_token|^token$|secret|api_?key", k, re.I):
                            vals.add(v)
                        else:
                            stack.append(v)
                elif isinstance(x, list):
                    stack.extend(x)
    vals.add("AlicePassword123!")
    return {v for v in vals if len(v) >= 6}


def scan(text: str, where: str, ctx: dict) -> list[tuple[str, str, str]]:
    f = []
    flat = _norm(text)
    unesc = _norm(text.replace("\\\\", "\\").replace("\\n", " ").replace("\\u20b9", "\u20b9"))
    hay = (flat, unesc)
    for ln in ctx["fix"]:
        if any(ln in h for h in hay):
            f.append(("a: fix/patch line", where, ln[:90]))
    for n in ctx["h_names"] | ctx["h_funcs"]:
        if n in text:
            f.append(("b: held-out name", where, n))
    for a in ctx["h_asserts"]:
        if any(a in h for h in hay):
            f.append(("b: held-out assertion", where, a[:90]))
    for a in ctx["annot"]:
        if any(a in h for h in hay):
            f.append(("c: seeded annotation", where, a[:90]))
    for name, rx in TOKEN_PATTERNS.items():
        m = rx.search(text)
        if m:
            f.append(("d: " + name, where, m.group(0)[:12] + "..."))
    for s in ctx["secrets"]:
        if s in text:
            f.append(("e: raw credential value", where, s[:4] + "..."))
    m = HOST_PATH.search(text)
    if m:
        f.append(("f: host path", where, m.group(0)))
    return f


@pytest.fixture(scope="module")
def ctx():
    c = dict(fix=fix_lines(), annot=annotation_texts(), secrets=secrets_from_fixture())
    c["h_names"], c["h_funcs"], c["h_asserts"] = heldout_markers()
    assert len(c["fix"]) >= 4 and len(c["h_funcs"]) >= 10 and len(c["annot"]) >= 3 and len(c["secrets"]) >= 2, {k: len(v) for k, v in c.items()}   # the derivation itself must find material
    return c


def collect_responses(tmp_path):
    api = TestClient(create_app(tmp_path / "runs"))
    got = []                                                                         # (label, text)
    ids = []
    for b in ("BUG-001", "BUG-002", "BUG-003"):
        ids.append(api.post(f"/api/ui/analyses/stored/{b}").json()["id"])
    live = _live_run(api)
    ids.append(live)
    seen_routes = set()
    for r in api.app.routes:
        if not hasattr(r, "methods") or "GET" not in r.methods or r.path.endswith("/stream"):          # the SSE stream replays the same persisted events that /events returns
            continue
        if r.path.startswith("/api/ui/demo/"):                                                       # demo runner routes take demo run ids: audited in test_demo_leak_audit.py
            continue
        if "{run_id}" in r.path:
            targets = [r.path.replace("{run_id}", i) for i in ids]
        elif "{alg}" in r.path:
            targets = [r.path.replace("{alg}", a) for a in ("replaydd", "ddmin", "probdd", "cdd_lite")]
        else:
            targets = [r.path]
        for t in targets:
            resp = api.get(t)
            assert resp.status_code == 200, (t, resp.status_code)
            got.append((f"GET {t}", resp.text)); seen_routes.add(r.path)
        if r.path.endswith("/report"):
            for i in ids:
                md = api.get(f"/api/ui/analyses/{i}/report?format=md")
                assert md.status_code == 200
                got.append((f"GET /api/ui/analyses/{i}/report?format=md", md.text))
    got.append(("POST /api/ui/har/validate", json.dumps(upload(api))))
    got.append(("POST /api/ui/repo/validate", api.post("/api/ui/repo/validate", json={"url": "https://github.com/owner/repository"}).text))
    got.append(("POST /api/ui/analyses/stored/BUG-001 (repeat)", api.post("/api/ui/analyses/stored/BUG-001").text))
    return got, seen_routes


def collect_files():
    got = [(f"snapshot/{p.name}", p.read_text(encoding="utf-8")) for p in sorted(SNAP.glob("*.json"))]
    if SITE.is_dir():
        for p in sorted(SITE.rglob("*")):
            if p.is_file() and p.suffix in (".html", ".js", ".json", ".txt", ".css") and "cache" not in p.parts and p.stat().st_size < 4_000_000:
                got.append((f"site/{p.relative_to(SITE).as_posix()}", p.read_text(encoding="utf-8", errors="replace")))
    return got


def test_no_evaluator_side_or_secret_material_reaches_any_ui_response_or_export(tmp_path, ctx):
    live, routes = collect_responses(tmp_path)
    files = collect_files()
    findings = []
    for label, text in live + files:
        findings += scan(text, label, ctx)
    print(f"\n{'surface':34}{'scanned':>9}{'findings':>10}")
    print(f"{'API GET/POST responses':34}{len(live):>9}{sum(1 for f in findings if f[1].startswith(('GET', 'POST'))):>10}   ({len(routes)} distinct GET routes, 4 analyses, JSON + Markdown reports)")
    print(f"{'snapshot data files':34}{sum(1 for l, _ in files if l.startswith('snapshot/')):>9}{sum(1 for f in findings if f[1].startswith('snapshot/')):>10}")
    print(f"{'built static snapshot site files':34}{sum(1 for l, _ in files if l.startswith('site/')):>9}{sum(1 for f in findings if f[1].startswith('site/')):>10}")
    print(f"derived patterns: {len(ctx['fix'])} fix lines, {len(ctx['h_names'])} held-out files, {len(ctx['h_funcs'])} held-out tests, {len(ctx['h_asserts'])} held-out assertions, {len(ctx['annot'])} annotation texts, {len(ctx['secrets'])} credential values")
    for f in findings[:40]:
        print("FINDING", f)
    assert not findings, f"{len(findings)} leak findings; first: {findings[:5]}"


def test_the_audit_itself_detects_each_class_of_leak(ctx):
    """Guard against a vacuous audit: feed each class to the scanner."""
    one = lambda s: {x[0][0] for x in scan(s, "x", ctx)}
    assert "a" in one(next(iter(ctx["fix"])))
    assert "b" in one(next(iter(ctx["h_funcs"]))) and "b" in one(next(iter(ctx["h_asserts"])))
    assert "c" in one(next(iter(ctx["annot"])))
    assert {"d"} <= one("key AIzaSyA1234567890abcdefghij and ghp_abcdefghijklmnop and Bearer abcdefghijklmnopqrstuvwxyz0123 and GEMINI_API_KEY=abcdef123456")
    assert "e" in one(next(iter(sorted(ctx["secrets"]))))
    assert "f" in one(r"path C:\\Users\\someone\\x") and "f" in one("/Users/someone/x")
    assert one("a perfectly ordinary sentence about checkout totals") == set()


def test_credential_literals_are_redacted_in_the_served_test_source_but_not_on_disk():
    src = 'A = os.environ.get("TARGET_ADMIN_PASSWORD", os.environ.get("X_PASSWORD", "AdminPassword123!"))\nb = {"password": os.environ.get("P", "AlicePassword123!")}\nc = "ordinary text 123"\n'
    out = lab_views.redact_credential_literals(src)
    assert "AdminPassword123!" not in out and "AlicePassword123!" not in out and out.count("[credential redacted]") == 2
    assert '"TARGET_ADMIN_PASSWORD"' in out and '"X_PASSWORD"' in out and '"password"' in out and 'c = "ordinary text 123"' in out
    served = TestClient(create_app(Path(__import__("tempfile").mkdtemp()))); served.post("/api/ui/analyses/stored/BUG-001")
    t = served.get("/api/ui/analyses/ST-BUG001/tests").json()["tests"][0]
    assert "Password123!" not in t["source_code"] and t["sha256"].startswith("f0a0cd6c") and "def test" in t["source_code"]      # displayed copy redacted; hash is of the untouched file
