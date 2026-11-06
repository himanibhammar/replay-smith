"""Stable, normalized failure fingerprinting excluding volatile dynamic values."""

import hashlib
import re
from typing import Optional
from urllib.parse import urlparse

from replaysmith.engine.replay.models.failure_signature import ResponseFingerprint

# Regexes to scrub volatile tokens from error messages
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
TIMESTAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?")
HEX_HASH_RE = re.compile(r"\b[0-9a-fA-F]{24,}\b")
NUMERIC_ID_RE = re.compile(r"\b\d{3,}\b")
DYNAMIC_PREFIXED_ID_RE = re.compile(r"\b[a-zA-Z]{2,6}_[a-zA-Z0-9_\-]{4,}\b")


class FailureFingerprintEngine:
    """Generates invariant structural fingerprints from failure evidence."""

    @classmethod
    def normalize_error_message(cls, raw_msg: Optional[str]) -> str:
        """Strip volatile timestamps, UUIDs, order IDs, and hex hashes from error strings."""
        if not raw_msg:
            return "NO_DETAIL"

        clean = raw_msg.strip()
        clean = UUID_RE.sub("<UUID>", clean)
        clean = TIMESTAMP_RE.sub("<TIMESTAMP>", clean)
        clean = HEX_HASH_RE.sub("<HASH>", clean)
        clean = DYNAMIC_PREFIXED_ID_RE.sub("<ID>", clean)
        # Collapse whitespace
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean

    @classmethod
    def normalize_path(cls, path_or_url: str) -> str:
        """Normalize URL path replacing terminal IDs or UUIDs with generic parameter tokens."""
        p = urlparse(path_or_url)
        path = p.path or "/"
        segments = [s for s in path.strip("/").split("/") if s]
        normalized_segments = []

        for seg in segments:
            if UUID_RE.fullmatch(seg):
                normalized_segments.append("{uuid}")
            elif seg.isdigit() and len(seg) >= 1:
                normalized_segments.append("{id}")
            elif DYNAMIC_PREFIXED_ID_RE.fullmatch(seg):
                normalized_segments.append("{id}")
            else:
                normalized_segments.append(seg)

        return "/" + "/".join(normalized_segments)

    @classmethod
    def compute_fingerprint(
        cls,
        status_code: int,
        method: str,
        path_or_url: str,
        step_index: int,
        error_message: Optional[str],
    ) -> ResponseFingerprint:
        """
        Compute deterministic ResponseFingerprint invariant across replay repetitions.
        """
        normalized_pattern = cls.normalize_error_message(error_message)
        normalized_path = cls.normalize_path(path_or_url)
        clean_method = method.upper().strip()

        # Build invariant seed string
        seed = f"{status_code}|{clean_method}|{normalized_path}|{normalized_pattern}"
        structural_hash = hashlib.sha256(seed.encode("utf-8")).hexdigest()

        return ResponseFingerprint(
            normalized_status_code=status_code,
            error_pattern=normalized_pattern,
            failing_method=clean_method,
            failing_path=normalized_path,
            failing_step_index=step_index,
            structural_hash=structural_hash,
        )
