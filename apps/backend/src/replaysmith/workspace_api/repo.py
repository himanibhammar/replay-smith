"""Repository URL validation. Offline by default; an opt-in, read-only, unauthenticated GitHub metadata lookup exists. No token is ever read or sent."""
from __future__ import annotations

import os
import re
from typing import Callable, Optional

from replaysmith.workspace_api.config import GITHUB_READ_FLAG

URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9_.-]{1,100}?)(?:\.git)?/?$")

# The only repositories whose SOURCE the engine can analyse: the two reference applications that live in this checkout.
LOCAL_FIXTURES = {
    "local:demoshop": {"name": "DemoShop (reference application)", "target": "demoshop", "default_branch": "main", "path": "demo-shop"},
    "local:taskboard": {"name": "TaskBoard (reference application)", "target": "taskboard", "default_branch": "main", "path": "taskboard-app"},
}


def parse_url(url: str) -> Optional[dict]:
    m = URL_RE.match((url or "").strip())
    if not m:
        return None
    owner, name = m.group(1), m.group(2)
    return {"owner": owner, "name": name, "canonical": f"https://github.com/{owner}/{name}"}


def github_read_enabled() -> bool:
    return os.environ.get(GITHUB_READ_FLAG) == "1"


def validate(value: str, fetch: Optional[Callable[[str, str], dict]] = None) -> dict:
    """value: 'local:demoshop' | 'local:taskboard' | a https://github.com/owner/name URL.

    access_status: local_fixture | unchecked_offline | public | not_found_or_private | check_failed.
    `fetch(owner, name)` returns {'default_branch': str, 'private': bool} and is only called when the opt-in flag is set (injectable for tests)."""
    value = (value or "").strip()
    if value in LOCAL_FIXTURES:
        f = LOCAL_FIXTURES[value]
        return {"valid": True, "kind": "local_fixture", "id": value, "display": f["name"], "owner": None, "name": f["path"], "default_branch": f["default_branch"],
                "branches": [f["default_branch"]], "access_status": "local_fixture", "target": f["target"], "analysable": True,
                "reason": "Source is read from this checkout; the engine can analyse it.", "errors": []}
    if "@" in value or value.lower().startswith(("git@", "ssh:", "http:")) :
        return {"valid": False, "kind": "invalid", "errors": ["Use a plain https://github.com/owner/repository URL. Credentials in a URL are not accepted."], "analysable": False}
    p = parse_url(value)
    if p is None:
        return {"valid": False, "kind": "invalid", "errors": ["Expected https://github.com/owner/repository"], "analysable": False}
    out = {"valid": True, "kind": "github", "id": p["canonical"], "display": f"{p['owner']}/{p['name']}", "owner": p["owner"], "name": p["name"],
           "default_branch": None, "branches": [], "access_status": "unchecked_offline", "target": None, "analysable": False,
           "reason": "URL is well-formed. Repository access was not checked (offline mode). The engine cannot analyse arbitrary repositories: analysis runs only on the local reference applications.",
           "errors": []}
    if github_read_enabled() and fetch is not None:
        try:
            meta = fetch(p["owner"], p["name"])
        except Exception as e:                                           # noqa: BLE001
            out.update(access_status="check_failed", reason=f"Metadata lookup failed ({type(e).__name__}).")
            return out
        if meta is None:
            out.update(access_status="not_found_or_private", reason="Not found or not public (no token is used, so private repositories cannot be seen).")
        else:
            out.update(access_status="public" if not meta.get("private") else "not_found_or_private", default_branch=meta.get("default_branch"),
                       branches=[meta["default_branch"]] if meta.get("default_branch") else [])
    return out


def fetch_public_metadata(owner: str, name: str) -> Optional[dict]:
    """Unauthenticated read of public repository metadata. Called only when REPLAYSMITH_UI_GITHUB_READ=1."""
    import httpx
    r = httpx.get(f"https://api.github.com/repos/{owner}/{name}", headers={"Accept": "application/vnd.github+json", "User-Agent": "replaysmith-ui"}, timeout=8.0)
    if r.status_code != 200:
        return None
    j = r.json()
    return {"default_branch": j.get("default_branch"), "private": bool(j.get("private"))}
