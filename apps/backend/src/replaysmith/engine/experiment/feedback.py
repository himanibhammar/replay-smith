"""Leakage-safe failure report for the next iteration. Built ONLY from agent-visible stage output (never the held-out suite)."""
from __future__ import annotations

import re

from replaysmith.engine.budget.redaction import scrub_text
from replaysmith.engine.experiment.policy import HELDOUT_STAGE, POLICY

_ASSERT = re.compile(r"^(E\s+|.*AssertionError|.*assert\s)", re.I)
_PATH = re.compile(r"[A-Za-z]:[\\/][^\s:'\"]*[\\/](src|tests)[\\/]")


_CRED = re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|authorization)\b(\s*[=:]\s*)(?:Bearer\s+)?\S+")
_BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}")


def _redact(t: str) -> str:
    return _BEARER.sub("Bearer [REDACTED]", _CRED.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", scrub_text(t)))


def _tidy(line: str) -> str:
    line = _PATH.sub(r"\1/", _redact(line.rstrip()))
    return line[:240]


def failing_assertion_line(tail: str) -> str:
    for ln in tail.splitlines():
        if ln.lstrip().startswith("E ") and ("assert" in ln.lower() or "error" in ln.lower()):
            return _tidy(ln.strip())
    for ln in tail.splitlines():
        if _ASSERT.match(ln):
            return _tidy(ln.strip())
    return ""


def build_feedback(failures: list[dict]) -> str:
    """failures: agent-visible stage outcomes with verdict != PASS, each {name, verdict, detail, tail}. Capped and redacted."""
    cap, nlines = POLICY["feedback"]["max_chars"], POLICY["feedback"]["tail_lines_max"]
    parts: list[str] = ["The previous attempt did not pass the checks you can see. Fix the cause with a new SEARCH/REPLACE edit."]
    for f in failures:
        if f["name"] == HELDOUT_STAGE:        # defence in depth: the held-out stage can never be fed back
            continue
        tail = [ln for ln in (f.get("tail") or "").splitlines() if ln.strip()][-nlines:]
        block = [f"- stage `{f['name']}`: {f['verdict']} ({_redact(str(f.get('detail', ''))[:160])})"]
        a = failing_assertion_line(f.get("tail") or "")
        if a:
            block.append(f"  failing line: {a}")
        if tail:
            block.append("  last output:")
            block += [f"    {_tidy(ln)}" for ln in tail]
        parts.append("\n".join(block))
        if sum(len(p) for p in parts) >= cap:
            break
    text = "\n".join(parts)
    return text if len(text) <= cap else text[: cap - 20].rstrip() + "\n[truncated]"


NO_EDIT_FEEDBACK = ("Your previous reply did not contain an edit that could be applied (no SEARCH/REPLACE block, or the SEARCH text "
                    "did not match the file exactly). Reply with one SEARCH/REPLACE block whose SEARCH text is copied exactly from the file.")
