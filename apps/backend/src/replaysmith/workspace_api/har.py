"""HAR validation, redaction and target-compatibility check. Pure functions, no network, no filesystem writes."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from replaysmith.workspace_api.config import MAX_HAR_BYTES, MAX_HAR_ENTRIES, MAX_JSON_DEPTH, UI_ENTRY_LIMIT

SENSITIVE_KEY = re.compile(r"(pass(word|wd)?|secret|token|api[-_]?key|authorization|credential|session|cookie|csrf|xsrf|signature|private[-_]?key)", re.I)
KEY_ALLOW = {"token_type"}                       # descriptive, not a secret
SENSITIVE_HEADERS = {"cookie", "set-cookie", "authorization", "proxy-authorization", "x-api-key", "x-auth-token", "x-csrf-token", "x-xsrf-token"}
STATIC_EXT = (".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".woff", ".woff2", ".ttf", ".map", ".webp")
BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")
KV_SECRET = re.compile(r"(?i)\b(password|passwd|token|secret|api[_-]?key)(\s*[=:]\s*)([^\s&\"',;]+)")
SCHEME = re.compile(r"^(Bearer|Token|Basic)\s+(\S.*)$", re.I)
LOOPBACK = {"localhost", "127.0.0.1", "::1", "[::1]"}

DEMOSHOP_MARKERS = ("/api/v1/cart", "/api/v1/checkout", "/api/v1/products", "/api/v1/coupons")
TASKBOARD_MARKERS = ("/api/v1/projects", "/api/v1/tasks")


class HarError(ValueError):
    """A blocking validation failure with a user-readable message."""


def _is_sensitive(key: str) -> bool:
    return key.lower() not in KEY_ALLOW and bool(SENSITIVE_KEY.search(key))


class Redactor:
    """Replaces each secret by a stable pseudonym: equal secrets stay equal (so value-flow inference still works), originals are never kept."""

    def __init__(self, salt: str) -> None:
        self.salt = salt
        self.count = 0

    def pseudo(self, value: Any) -> str:
        self.count += 1
        return "[REDACTED:" + hashlib.sha256((self.salt + str(value)).encode("utf-8")).hexdigest()[:8] + "]"

    def walk(self, obj: Any, hot: bool = False) -> Any:
        if isinstance(obj, dict):
            return {k: self.walk(v, hot or _is_sensitive(str(k))) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.walk(v, hot) for v in obj]
        if hot and obj is not None and not isinstance(obj, bool):
            return self.pseudo(obj)
        return obj

    def text(self, s: str) -> str:
        s = BEARER.sub(lambda m: "Bearer " + self.pseudo(m.group(0)), s)
        return KV_SECRET.sub(lambda m: m.group(1) + m.group(2) + self.pseudo(m.group(3)), s)

    def body(self, text: str, mime: str) -> str:
        if not text:
            return text
        try:
            return json.dumps(self.walk(json.loads(text)), separators=(",", ":"))
        except (ValueError, RecursionError):
            pass
        if "x-www-form-urlencoded" in (mime or ""):
            pairs = [(k, self.pseudo(v) if _is_sensitive(k) else v) for k, v in parse_qsl(text, keep_blank_values=True)]
            return urlencode(pairs)
        return self.text(text)

    def headers(self, headers: list) -> list:
        out = []
        for h in headers or []:
            if isinstance(h, dict) and "name" in h:
                n = str(h["name"]).lower()
                v = h.get("value", "")
                if n in SENSITIVE_HEADERS or _is_sensitive(n):
                    m = SCHEME.match(str(v))
                    # keep the scheme and pseudonymise only the token, so the same token in a login response body and in a later
                    # Authorization header still compares equal (value-flow inference and replay rebinding depend on that)
                    v = f"{m.group(1)} {self.pseudo(m.group(2))}" if m else self.pseudo(v)
                out.append({**h, "value": v})
        return out

    def url(self, url: str) -> str:
        try:
            sp = urlsplit(url)
        except ValueError:
            return "[UNPARSEABLE URL]"
        if not sp.query:
            return url
        q = [(k, self.pseudo(v) if _is_sensitive(k) else v) for k, v in parse_qsl(sp.query, keep_blank_values=True)]
        return urlunsplit((sp.scheme, sp.netloc, sp.path, urlencode(q, safe="[]:"), sp.fragment))


def _depth_ok(root: Any) -> bool:
    stack = [(root, 1)]
    while stack:
        o, d = stack.pop()
        if d > MAX_JSON_DEPTH:
            return False
        if isinstance(o, dict):
            stack += [(v, d + 1) for v in o.values() if isinstance(v, (dict, list))]
        elif isinstance(o, list):
            stack += [(v, d + 1) for v in o if isinstance(v, (dict, list))]
    return True


def parse(raw: bytes) -> dict:
    """Return the parsed HAR or raise HarError. Never evaluates or fetches anything."""
    if len(raw) > MAX_HAR_BYTES:
        raise HarError(f"file is larger than the {MAX_HAR_BYTES // (1024 * 1024)} MB limit")
    if not raw.strip():
        raise HarError("file is empty")
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise HarError("file is not valid UTF-8 text")
    except RecursionError:
        raise HarError("JSON is nested too deeply")
    except ValueError as e:
        raise HarError(f"file is not valid JSON ({str(e)[:80]})")
    if not isinstance(doc, dict) or not isinstance(doc.get("log"), dict):
        raise HarError("not a HAR file: top-level 'log' object is missing")
    entries = doc["log"].get("entries")
    if not isinstance(entries, list):
        raise HarError("not a HAR file: 'log.entries' must be a list")
    if not entries:
        raise HarError("the HAR contains no entries")
    if len(entries) > MAX_HAR_ENTRIES:
        raise HarError(f"the HAR has {len(entries)} entries; the limit is {MAX_HAR_ENTRIES}")
    if not _depth_ok(doc):
        raise HarError(f"JSON is nested deeper than {MAX_JSON_DEPTH} levels")
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or not isinstance(e.get("request"), dict) or not isinstance(e.get("response"), dict):
            raise HarError(f"entry {i} lacks a request/response object")
        if not isinstance(e["request"].get("url"), str) or not isinstance(e["request"].get("method"), str):
            raise HarError(f"entry {i} lacks a request method or url")
    return doc


def redact(doc: dict, salt: str) -> tuple[dict, int]:
    """Deep-copy semantics: returns a redacted HAR and the number of redactions. The input is not modified."""
    r = Redactor(salt)
    out = json.loads(json.dumps(doc))            # copy
    for e in out["log"]["entries"]:
        rq, rs = e["request"], e["response"]
        rq["url"] = r.url(rq["url"])
        rq["headers"] = r.headers(rq.get("headers", []))
        rs["headers"] = r.headers(rs.get("headers", []))
        for c in (rq, rs):
            if isinstance(c.get("cookies"), list):
                c["cookies"] = [{**ck, "value": r.pseudo(ck.get("value", ""))} for ck in c["cookies"] if isinstance(ck, dict)]
        if isinstance(rq.get("queryString"), list):
            rq["queryString"] = [{**q, "value": r.pseudo(q.get("value", "")) if _is_sensitive(str(q.get("name", ""))) else q.get("value", "")} for q in rq["queryString"] if isinstance(q, dict)]
        pd = rq.get("postData")
        if isinstance(pd, dict):
            if isinstance(pd.get("text"), str):
                pd["text"] = r.body(pd["text"], pd.get("mimeType", ""))
            if isinstance(pd.get("params"), list):
                pd["params"] = [{**p, "value": r.pseudo(p.get("value", "")) if _is_sensitive(str(p.get("name", ""))) else p.get("value", "")} for p in pd["params"] if isinstance(p, dict)]
        ct = rs.get("content")
        if isinstance(ct, dict) and isinstance(ct.get("text"), str) and ct.get("encoding") != "base64":
            ct["text"] = r.body(ct["text"], ct.get("mimeType", ""))
        if isinstance(rs.get("redirectURL"), str):
            rs["redirectURL"] = r.url(rs["redirectURL"])
    return out, r.count


def _is_static(url: str, mime: str) -> bool:
    path = urlsplit(url).path.lower()
    return path.endswith(STATIC_EXT) or any(mime.startswith(p) for p in ("image/", "font/", "text/css", "application/javascript", "text/javascript"))


def target_compatibility(paths: list[str]) -> dict:
    """Which reference application, if any, the recorded API paths belong to. Replay always targets the local reference app (the recorded host is rewritten)."""
    low = [p.lower() for p in paths]
    d = sum(any(p.startswith(m) for m in DEMOSHOP_MARKERS) for p in low)
    t = sum(any(p.startswith(m) for m in TASKBOARD_MARKERS) for p in low)
    if d and not t:
        target = "demoshop"
    elif t and not d:
        target = "taskboard"
    elif d and t:
        target = "ambiguous"
    else:
        target = None
    reason = {
        "demoshop": "request paths match the DemoShop reference application",
        "taskboard": "request paths match the TaskBoard reference application",
        "ambiguous": "request paths match both reference applications",
        None: "no request path matches DemoShop or TaskBoard: validated, but not analysable by the current engine",
    }[target]
    return {"target": target, "supported": target in ("demoshop", "taskboard"), "demoshop_matches": d, "taskboard_matches": t, "reason": reason}


def report(raw: bytes, filename: str = "upload.har") -> tuple[dict, dict | None]:
    """(validation report for the UI, parsed document or None when blocking errors exist)."""
    sha = hashlib.sha256(raw).hexdigest()
    base = {"filename": re.sub(r"[^A-Za-z0-9._-]", "_", filename or "upload.har")[:120], "size_bytes": len(raw), "sha256": sha, "errors": [], "warnings": []}
    try:
        doc = parse(raw)
    except HarError as e:
        return {**base, "valid": False, "errors": [str(e)], "entries": 0, "relevant_entries": 0, "entry_list": [], "target": None}, None
    entries = doc["log"]["entries"]
    rows, relevant, hosts, status = [], 0, {}, {}
    paths = []
    for i, e in enumerate(entries):
        rq, rs = e["request"], e["response"]
        sp = urlsplit(rq["url"])
        mime = str((rs.get("content") or {}).get("mimeType", ""))
        rel = not _is_static(rq["url"], mime)
        relevant += rel
        hosts[sp.netloc] = hosts.get(sp.netloc, 0) + 1
        st = rs.get("status", 0) if isinstance(rs.get("status", 0), int) else 0
        status[str(st // 100) + "xx"] = status.get(str(st // 100) + "xx", 0) + 1
        if rel:
            paths.append(sp.path)
        if len(rows) < UI_ENTRY_LIMIT:
            rows.append({"index": i, "method": rq["method"].upper(), "path": sp.path, "host": sp.netloc, "status": st, "time_ms": e.get("time"), "mime": mime, "relevant": rel})
    compat = target_compatibility(paths)
    failing = [r for r in rows if r["status"] >= 400]
    if not failing:
        base["warnings"].append("No response with status >= 400 was recorded. The replay failure detector only recognises HTTP status >= 400, so a silent wrong-value failure cannot be reproduced.")
    if any(h.split(":")[0].lower() not in LOOPBACK for h in hosts):
        base["warnings"].append("The recorded hosts are not local; replay always targets the local reference application and rewrites the host.")
    if len(entries) > UI_ENTRY_LIMIT:
        base["warnings"].append(f"Only the first {UI_ENTRY_LIMIT} entries are listed in this view.")
    return {**base, "valid": True, "entries": len(entries), "relevant_entries": relevant, "hosts": hosts, "status_classes": status,
            "failing_entries": len(failing), "first_failure_index": failing[0]["index"] if failing else None,
            "entry_list": rows, "target": compat}, doc
