"""Deterministic failure categorisation (precedence documented in policy.CATEGORY_PRECEDENCE and tested one rule at a time)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional

from replaysmith.engine.experiment.policy import CATEGORY_PRECEDENCE
from replaysmith.engine.validation.evidence_validity import enclosing_function

BUDGET_OUTCOMES = {"DENIED_PROJECT_CAP_EXCEEDED", "DENIED_PURPOSE_CAP_EXCEEDED", "DENIED_PRICE_UNVERIFIED", "DENIED_FX_UNVERIFIED",
                   "DENIED_UNKNOWN_MODEL", "DENIED_UNKNOWN_PURPOSE"}
INFRA_MARKERS = ("apiconnectionerror", "ratelimiterror", "connection error", "service unavailable", "internal server error",
                 "timed out", "upstream_circuit_open", "max_requests_per_run", "litellm.apierror", "litellm.timeout")
MALFORMED_MARKERS = ("failed to match", "failed to exactly match", "searchreplacenoexactmatch", "no exact match", "did not match", "search/replace block", "unable to apply", "could not apply", "malformed",
                     "did not conform")


@dataclass
class IterationSignal:
    kind: str                 # "OK" | "INFRA" | "BUDGET"
    reason: str = ""
    malformed: bool = False   # an edit was attempted but could not be applied


def classify_iteration(res) -> IterationSignal:
    """res: AiderResult-like (timed_out, error, patch, stdout, proxy_usage)."""
    outcomes = set((getattr(res, "proxy_usage", None) or {}).get("outcomes", []))
    if outcomes & BUDGET_OUTCOMES:
        return IterationSignal("BUDGET", ",".join(sorted(outcomes & BUDGET_OUTCOMES)))
    if getattr(res, "timed_out", False):
        return IterationSignal("INFRA", "aider subprocess timed out")
    up = sorted(o for o in outcomes if o.startswith("UPSTREAM_"))
    if up:
        return IterationSignal("INFRA", ",".join(up))
    if getattr(res, "error", None):
        return IterationSignal("INFRA", str(res.error)[:160])
    out = (getattr(res, "stdout", "") or "").lower()
    has_patch = bool((getattr(res, "patch", "") or "").strip())
    reconciled = int((getattr(res, "proxy_usage", None) or {}).get("requests_reconciled", 0) or 0)
    # stdout fallback only when no request completed at all: our own one-request cap refusing Aider's reflection retry (HTTP 429
    # from the proxy) shows the same words but is the intended behaviour, not an infrastructure failure
    if not has_patch and reconciled == 0 and any(m in out for m in INFRA_MARKERS):
        return IterationSignal("INFRA", "provider/proxy error visible in Aider output")
    malformed = (not has_patch) and any(m in out for m in MALFORMED_MARKERS)
    return IterationSignal("OK", malformed=malformed)


def changed_old_lines(diff: str) -> dict[str, list[int]]:
    """file -> 1-based line numbers (in the BASELINE file) that the diff changes; pure insertions anchor at the following line."""
    out: dict[str, list[int]] = {}
    path, old, removed_in_block = None, 0, False
    for ln in diff.splitlines():
        if ln.startswith("--- "):
            path = None if ln.startswith("--- /dev/null") else re.sub(r"^--- (a/)?", "", ln).strip()
        elif ln.startswith("+++ "):
            if path is None:
                path = re.sub(r"^\+\+\+ (b/)?", "", ln).strip()
        elif ln.startswith("@@"):
            old = int(re.match(r"@@ -(\d+)", ln).group(1)) - 1
            removed_in_block = False
        elif path is None or ln.startswith(("diff ", "index ", "new file", "deleted file")):
            continue
        elif ln.startswith("-"):
            old += 1
            removed_in_block = True
            out.setdefault(path, []).append(old)
        elif ln.startswith("+"):
            if not removed_in_block:                      # pure insertion: anchor at the following baseline line
                out.setdefault(path, []).append(old + 1)
        elif ln.startswith("\\"):
            continue
        else:
            old += 1
            removed_in_block = False
    return out


def edited_locations(diff: str, baseline_source: Callable[[str], Optional[str]]) -> list[tuple[str, Optional[str]]]:
    """[(file, enclosing function name or None)] for every changed line, resolved against the baseline source."""
    res: list[tuple[str, Optional[str]]] = []
    for f, lines in changed_old_lines(diff).items():
        src = baseline_source(f)
        for n in sorted(set(lines)):
            fn = None
            if src is not None:
                try:
                    fn = enclosing_function(src, n)
                except SyntaxError:
                    fn = None
            if (f, fn) not in res:
                res.append((f, fn))
    return res


def location_matches(edits: list[tuple[str, Optional[str]]], defect_file: str, defect_function: Optional[str]) -> bool:
    return any(f == defect_file and fn == defect_function for f, fn in edits)


def categorize_attempt(*, infra: bool, budget_stop: bool, final_diff_empty: bool, malformed_seen: bool, scope_blocked: bool,
                       accepted: Optional[bool], rejected_at: Optional[str], visible_pass: bool, location_ok: Optional[bool]) -> str:
    """First matching rule of CATEGORY_PRECEDENCE wins."""
    if infra:
        return "INFRA_FAILURE"
    if budget_stop:
        return "BUDGET_STOP"
    if final_diff_empty:
        return "MALFORMED_EDIT" if malformed_seen else "NO_EDIT"
    if scope_blocked or rejected_at in ("patch_inspection", "final_tree_secret_scan"):
        return "SCOPE_VIOLATION"
    if accepted:
        return "ACCEPTED"
    if visible_pass:
        return "OVERFIT"
    return "WRONG_LOGIC" if location_ok else "WRONG_LOCATION"


assert set(CATEGORY_PRECEDENCE) == {"INFRA_FAILURE", "BUDGET_STOP", "MALFORMED_EDIT", "NO_EDIT", "SCOPE_VIOLATION", "ACCEPTED", "OVERFIT",
                                    "WRONG_LOCATION", "WRONG_LOGIC"}
