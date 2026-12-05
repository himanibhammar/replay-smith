"""Build an ``EvidenceBundle`` from REAL stored artifacts: a recorded HAR, a pipeline-results JSON (reproduction fingerprint,
ReplayDD kept steps, Necessity roles, localization top-1), an optional canonical localization report, and the synthesized test file.
Nothing is invented: a field with no stored source stays empty and the spec simply omits that section.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from replaysmith.engine.repair.spec_builder import EvidenceBundle

_ASSERT_MSG = re.compile(r"Assertion failed: (.+?)\.?\s*\"?\s*$")


def _path(url: str) -> str:
    return "/" + url.split("://", 1)[-1].split("/", 1)[-1].split("?")[0]


def _payload(entry: dict):
    pd = entry["request"].get("postData")
    if not pd or not pd.get("text"):
        return None
    try:
        return json.loads(pd["text"])
    except ValueError:
        return {"raw": pd["text"][:200]}


def _message(entry: dict) -> str:
    try:
        j = json.loads(entry["response"]["content"]["text"])
    except Exception:
        return ""
    d = j.get("detail", j) if isinstance(j, dict) else j
    if isinstance(d, dict):
        return str(d.get("message") or d.get("error_code") or d)
    return str(d)


def assertions_from_test(test_file: Path, limit: int = 40) -> list[str]:
    seen: list[str] = []
    for line in Path(test_file).read_text(encoding="utf-8").splitlines():
        m = _ASSERT_MSG.search(line.strip().rstrip('",)').strip())
        if line.strip().startswith('f"Assertion failed:') and m:
            t = re.sub(r"\.\.\s*$", "", m.group(1)).strip()
            if t and t not in seen and "HTTP {" not in t and "required field" not in t and "access_token" not in t and "/auth/login" not in t:
                seen.append(t)
    return seen[:limit]


def bundle_from_artifacts(har_path: Path, pipeline: dict, test_file: Optional[Path], editable_pool: list[str], title: str,
                          loc_report: Optional[dict] = None) -> EvidenceBundle:
    har = json.loads(Path(har_path).read_text(encoding="utf-8"))["log"]["entries"]
    trace = [f"{e['request']['method']} {_path(e['request']['url'])} -> {e['response']['status']}" for e in har]
    fail = next(e for e in reversed(har) if e["response"]["status"] >= 400)
    repro = pipeline.get("reproduction", {})
    kept = (pipeline.get("replaydd") or {}).get("kept") or []
    minimized = [{"step": int(k[1:]), "method": har[int(k[1:])]["request"]["method"], "path": _path(har[int(k[1:])]["request"]["url"]),
                  "payload": _payload(har[int(k[1:])])} for k in kept]
    roles = (pipeline.get("necessity") or {}).get("roles") or {}
    loc: list[dict] = []
    note = ""
    if loc_report:
        tie = (loc_report.get("discrimination_summary") or {}).get("highest_scoring_tie_group_size", 0)
        loc = [{"file": r["file_path"], "line": r["line_number"], "score": r["ochiai_score"], "tie_group": tie} for r in loc_report["rankings"][:3]]
    elif (pipeline.get("localization") or {}).get("top1"):
        l = pipeline["localization"]
        f, ln = l["top1"].rsplit(":", 1)
        loc = [{"file": f, "line": int(ln), "score": "n/a", "tie_group": l.get("top_tie_group")}]
    return EvidenceBundle(
        title=title,
        symptom={"method": fail["request"]["method"], "path": _path(fail["request"]["url"]), "status": fail["response"]["status"], "message": _message(fail)},
        trace=trace, failing_request=_payload(fail), minimized=minimized, roles=roles,
        fingerprint=repro.get("structural_hash", ""),
        test_assertions=assertions_from_test(test_file) if test_file else [], localization=loc, localization_note=note, editable_pool=editable_pool)
