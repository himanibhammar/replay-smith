"""Secret scrubbing for logs, ledger notes and exceptions."""

import logging
import re
import threading
from typing import Iterable, List

_PATTERNS = [
    (re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]{8,}", re.I), "Bearer [REDACTED]"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"sk-[A-Za-z0-9_\-]{16,}"), "sk-[REDACTED]"),
    (re.compile(r"AQ\.[A-Za-z0-9_\-]{20,}"), "AQ.[REDACTED]"),
    (re.compile(r"(?i)(api[_-]?key|token|authorization)(\"?\s*[:=]\s*\"?)[A-Za-z0-9_\-\.]{12,}"), r"\1\2[REDACTED]"),
    (re.compile(r"key=[A-Za-z0-9_\-]{16,}"), "key=[REDACTED]"),
]


class SecretScrubber:
    """Redacts regex-matched secrets plus any exact secret values registered at runtime."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._lock = threading.Lock()
        self._secrets: List[str] = []
        for s in secrets:
            self.register(s)

    def register(self, secret: str) -> None:
        if secret and len(secret) >= 6:
            with self._lock:
                if secret not in self._secrets:
                    self._secrets.append(secret)

    def scrub(self, text: str) -> str:
        if not text:
            return text
        out = str(text)
        with self._lock:
            known = list(self._secrets)
        for s in known:
            out = out.replace(s, "[REDACTED]")
        for pat, repl in _PATTERNS:
            out = pat.sub(repl, out)
        return out


_DEFAULT = SecretScrubber()


def scrub_text(text: str) -> str:
    return _DEFAULT.scrub(text)


class SecretScrubbingFilter(logging.Filter):
    """Logging filter that redacts secrets from message and args before any handler sees them."""

    def __init__(self, scrubber: SecretScrubber = _DEFAULT) -> None:
        super().__init__()
        self.scrubber = scrubber

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)
        record.msg = self.scrubber.scrub(msg)
        record.args = ()
        if record.exc_info and record.exc_info[1] is not None:
            record.exc_text = self.scrubber.scrub(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True
