"""Reads of files that another process may be writing or that a Windows scanner has open for a moment.

``read_text`` retries a short, fixed number of times on PermissionError (5 tries over about 250 ms). If the file is still locked it raises ``FileLocked``, which the API turns
into a 503 "try again": it never returns a partial, empty or stale substitute and never pretends the file does not exist."""
from __future__ import annotations

import time
from pathlib import Path

TRIES = 5
DELAY_S = 0.0625                                   # 4 pauses of 62.5 ms = 250 ms in total
_sleep = time.sleep                                # replaced by the tests


class FileLocked(OSError):
    """The file stayed locked for every try."""


def read_text(path: Path, encoding: str = "utf-8") -> str:
    path = Path(path)
    for attempt in range(TRIES):
        try:
            return path.read_text(encoding=encoding)
        except PermissionError:
            if attempt == TRIES - 1:
                raise FileLocked(f"{path.name} is locked by another process; try again in a moment") from None
            _sleep(DELAY_S)
    raise FileLocked(path.name)                    # unreachable; keeps the type checker honest
