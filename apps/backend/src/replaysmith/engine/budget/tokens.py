"""Conservative token estimation used only when upstream usage is missing or for pre-call reservations."""

import math


def estimate_tokens(text: str) -> int:
    """Deliberately over-estimates (~1 token per 3 UTF-8 bytes) so reservations err on the safe side."""
    if not text:
        return 0
    return int(math.ceil(len(text.encode("utf-8")) / 3.0))
