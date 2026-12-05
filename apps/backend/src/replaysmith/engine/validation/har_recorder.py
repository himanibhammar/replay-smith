"""Record a real HTTP session against a live DemoShop target as a HAR file.

Used to produce production-like HAR scenarios for seeded defects: requests are sent to an actual
(buggy) target and the genuine responses are stored. Nothing in the HAR is hand-edited.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from typing import Any

import httpx

DEFAULT_RECORDED_HOST = "http://localhost:8001"  # same recorded host as the existing BUG-001 HAR


def record_har(base_url: str, steps: list[dict[str, Any]], out: Path, creator: str = "replaysmith-validation-recorder") -> list[int]:
    """steps: dicts with method, path, optional json, auth(bool). Returns the HTTP statuses observed."""
    token: str | None = None
    entries, statuses = [], []
    with httpx.Client(base_url=base_url, timeout=30.0) as c:
        for st in steps:
            hdrs = {"Content-Type": "application/json"} if "json" in st else {}
            if st.get("auth") and token:
                hdrs["Authorization"] = f"Bearer {token}"
            body = json.dumps(st["json"]) if "json" in st else None
            t0 = time.monotonic()
            started = dt.datetime.now(dt.timezone.utc).isoformat()
            r = c.request(st["method"], st["path"], headers=hdrs, content=body)
            ms = int((time.monotonic() - t0) * 1000)
            try:
                j = r.json()
                d = j.get("data", j) if isinstance(j, dict) else {}
                if isinstance(d, dict) and d.get("access_token"):
                    token = d["access_token"]
            except Exception:
                pass
            statuses.append(r.status_code)
            req_headers = [{"name": k, "value": v} for k, v in hdrs.items()]
            entries.append({
                "startedDateTime": started, "time": ms,
                "request": {"method": st["method"], "url": DEFAULT_RECORDED_HOST + st["path"], "httpVersion": "HTTP/1.1",
                            "headers": req_headers, "queryString": [], "cookies": [], "headersSize": -1,
                            "bodySize": len(body or ""),
                            **({"postData": {"mimeType": "application/json", "text": body}} if body else {})},
                "response": {"status": r.status_code, "statusText": r.reason_phrase, "httpVersion": "HTTP/1.1",
                             "headers": [{"name": "Content-Type", "value": "application/json"}], "cookies": [],
                             "content": {"size": len(r.text), "mimeType": "application/json", "text": r.text},
                             "redirectURL": "", "headersSize": -1, "bodySize": len(r.text)},
                "cache": {}, "timings": {"send": 0, "wait": ms, "receive": 0},
            })
    har = {"log": {"version": "1.2", "creator": {"name": creator, "version": "1.0"}, "entries": entries}}
    out.write_text(json.dumps(har, indent=2), encoding="utf-8")
    return statuses
