"""Data for the Request Replay Viewer: the RECORDED session (from the redacted HAR) plus, when they exist, real replay results and the stored fingerprint.

Nothing is simulated. There is no browser capture anywhere in the engine, so the browser view is reported as unavailable."""
from __future__ import annotations

import json
from urllib.parse import urlsplit

from replaysmith.workspace_api import har as H
from replaysmith.workspace_api.config import ROOT
from replaysmith.workspace_api.runs import RunStore
from replaysmith.workspace_api import stored

BODY_LIMIT = 6000
BROWSER = {"available": False, "reason": "ReplaySmith replays HTTP requests. The reference applications are API-only and no browser capture (screenshots, DOM, console, video) exists in this checkout."}


def _clip(s, n=BODY_LIMIT):
    if not isinstance(s, str):
        return s
    return s if len(s) <= n else s[:n] + f"\n… ({len(s) - n} more characters not shown)"


def recorded_entries(doc: dict) -> list[dict]:
    rows = []
    t0 = None
    for i, e in enumerate(doc["log"]["entries"]):
        rq, rs = e["request"], e["response"]
        sp = urlsplit(rq["url"])
        pd = rq.get("postData") or {}
        ct = rs.get("content") or {}
        started = e.get("startedDateTime")
        rows.append({"index": i, "method": rq["method"].upper(), "url": rq["url"], "path": sp.path + (("?" + sp.query) if sp.query else ""), "host": sp.netloc,
                     "status": rs.get("status") if isinstance(rs.get("status"), int) else 0, "status_text": rs.get("statusText", ""), "time_ms": e.get("time"), "started": started,
                     "request_headers": [{"name": h["name"], "value": h["value"]} for h in rq.get("headers", []) if isinstance(h, dict) and "name" in h],
                     "request_body": _clip(pd.get("text")) if pd.get("text") else None,
                     "response_headers": [{"name": h["name"], "value": h["value"]} for h in rs.get("headers", []) if isinstance(h, dict) and "name" in h],
                     "response_body": _clip(ct.get("text")) if ct.get("text") and ct.get("encoding") != "base64" else None,
                     "mime": ct.get("mimeType", "")})
    return rows


def _recorded_doc(store: RunStore, run: dict) -> tuple[dict | None, str]:
    p = store._dir(run["id"]) / "har_redacted.json"
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8")), "recorded session: the redacted copy of your HAR"
    bug = run["inputs"].get("bug_id")
    if bug in stored.BUGS:
        raw = (ROOT / stored.BUGS[bug]["har"]).read_bytes()
        return H.redact(H.parse(raw), "view")[0], "recorded session: repository fixture HAR (redacted when shown)"
    return None, ""


def build(store: RunStore, run_id: str) -> dict:
    run = store.get(run_id)
    doc, label = _recorded_doc(store, run)
    entries = recorded_entries(doc) if doc else []
    failing = next((e["index"] for e in entries if e["status"] >= 400), None)
    rp = store._dir(run_id) / "replay.json"
    replays = json.loads(rp.read_text(encoding="utf-8"))["replays"] if rp.is_file() else []
    st = run["stages"]["replay"]
    stored_fp = None
    if run["mode"] == "stored" and st["status"] == "completed":
        stored_fp = {"summary": st["summary"], "artifacts": st["artifacts"], "source": "stored"}
    return {"run_id": run_id, "browser_view": BROWSER, "recorded": {"label": label, "source": "stored" if run["mode"] == "stored" else "live", "entries": entries, "first_failure_index": failing},
            "replays": replays, "stored_fingerprint": stored_fp, "replay_stage": {"status": st["status"], "note": st["note"], "source": st["source"]},
            "not_captured": ["browser screenshots", "DOM snapshots", "browser console messages", "application state snapshots"]}
