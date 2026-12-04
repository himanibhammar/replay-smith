"""Secret scanner: regex patterns plus a Shannon-entropy check on quoted tokens.

SCANNER IDENTITY (reported in verdicts): ``builtin-patterns+entropy``. ``detect-secrets`` and ``gitleaks``
are NOT installed in this environment, so no external scanner is used. This is a heuristic, not a proof of
absence of secrets.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

SCANNER = "builtin-patterns+entropy"

_PATTERNS = [
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}")),
    ("google_oauth_token", re.compile(r"\bAQ\.[A-Za-z0-9_\-]{20,}")),
    ("openai_style_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}")),
    ("bearer_token", re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]{20,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")),
    ("credential_assignment", re.compile(r"(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d)\b\s*[:=]\s*[\"'][^\"'\s]{12,}[\"']")),
]
_QUOTED = re.compile(r"[\"']([A-Za-z0-9+/=_\-]{24,})[\"']")


@dataclass(frozen=True)
class SecretFinding:
    rule: str
    where: str
    line: int
    preview: str  # always redacted


def _entropy(s: str) -> float:
    return -sum((s.count(c) / len(s)) * math.log2(s.count(c) / len(s)) for c in set(s))


def _redact(line: str, m: re.Match) -> str:
    t = m.group(0)
    return (line[:m.start()] + t[:4] + "…[REDACTED]" + line[m.end():]).strip()[:120]


def scan_lines(lines: Iterable[tuple[str, int, str]]) -> list[SecretFinding]:
    """lines: (where, lineno, text)."""
    out: list[SecretFinding] = []
    for where, no, text in lines:
        hit = False
        for rule, pat in _PATTERNS:
            m = pat.search(text)
            if m:
                out.append(SecretFinding(rule, where, no, _redact(text, m)))
                hit = True
                break
        if hit:
            continue
        for m in _QUOTED.finditer(text):
            tok = m.group(1)
            if _entropy(tok) >= 4.2 and not tok.isalpha():
                out.append(SecretFinding("high_entropy_string", where, no, _redact(text, m)))
                break
    return out


_TEXT_EXT = {".py", ".txt", ".md", ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".env", ".sh", ".html", ".js"}


def scan_tree(root: Path, skip_dirs: tuple[str, ...] = (".git", "__pycache__", ".pytest_cache", "node_modules")) -> list[SecretFinding]:
    """Scan every text file under root. Seed credentials in test files are expected, so callers decide policy."""
    found: list[SecretFinding] = []
    for p in sorted(Path(root).rglob("*")):
        if not p.is_file() or any(part in skip_dirs for part in p.parts) or p.suffix.lower() not in _TEXT_EXT:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        rel = p.relative_to(root).as_posix()
        found += scan_lines((rel, i, l) for i, l in enumerate(text.splitlines(), 1))
    return found
