"""Structural and heuristic classification engine for extracted dynamic values."""

import math
import re
from collections import Counter
from datetime import datetime
from typing import List, Optional

from replaysmith.engine.rebinding.models.dynamic_value import (
    DynamicValue,
    SensitivityClassification,
    ValueType,
)

# UUID pattern (v1-v5)
UUID_PATTERN = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"
)

# Prefixed domain identifiers (e.g., ord_12345, usr_abc, cart_999)
PREFIXED_ID_PATTERN = re.compile(r"^[a-zA-Z]{2,10}_[a-zA-Z0-9_\-]{3,64}$")

# Hex token (32+ chars, e.g. MD5, SHA, session hashes)
HEX_TOKEN_PATTERN = re.compile(r"^[0-9a-fA-F]{24,}$")

# JWT token pattern (header.payload.signature)
JWT_PATTERN = re.compile(r"^ey[a-zA-Z0-9_-]+\.ey[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+$")

# Sensitive key indicator substrings
SENSITIVE_KEY_SUBSTRINGS = {
    "password",
    "secret",
    "apikey",
    "api_key",
    "private_key",
    "access_token",
    "refresh_token",
    "auth_token",
    "authorization",
    "credential",
    "credit_card",
    "cvv",
}


def calculate_shannon_entropy(s: str) -> float:
    """Calculate the Shannon entropy of a string (bits per symbol)."""
    if not s:
        return 0.0
    counts = Counter(s)
    length = len(s)
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


def is_iso_timestamp(s: str) -> bool:
    """Check if a string is a standard ISO-8601 timestamp."""
    if len(s) < 10 or len(s) > 35:
        return False
    # Quick check for standard date separators
    if not (s[4] == "-" and s[7] == "-"):
        return False
    try:
        # Standard library datetime handles ISO-8601 in fromisoformat
        clean = s.replace("Z", "+00:00")
        datetime.fromisoformat(clean)
        return True
    except Exception:
        return False


class ValueClassifier:
    """Classifies extracted values into typed semantic categories and sensitivity tiers."""

    @classmethod
    def classify_value(cls, candidate: DynamicValue) -> DynamicValue:
        """Analyze extracted dynamic value, assigning ValueType and SensitivityClassification."""
        val = candidate.extracted_value.strip()
        loc = candidate.original_location
        meta = candidate.structural_metadata or {}

        # 1. Sensitivity Classification
        sensitivity = SensitivityClassification.ORDINARY
        if val.startswith("PSEUDO_") or "PSEUDO_" in val:
            sensitivity = SensitivityClassification.PSEUDONYMIZED_SECRET
        else:
            # Check key names across location descriptor
            keys_to_check = [
                loc.header_name or "",
                loc.query_param_name or "",
                loc.cookie_name or "",
                loc.form_field_name or "",
                meta.get("leaf_key", ""),
            ]
            for key in keys_to_check:
                k_lower = key.lower()
                if any(sub in k_lower for sub in SENSITIVE_KEY_SUBSTRINGS):
                    sensitivity = SensitivityClassification.SENSITIVE_PROTECTED
                    break

        # 2. Structural & Semantic Value Type Classification
        classified_type = candidate.value_type

        # If already identified as cookie/session from cookie extractor, retain or refine
        if candidate.value_type in (ValueType.COOKIE, ValueType.SESSION_IDENTIFIER):
            classified_type = candidate.value_type
        # Pseudonymized secrets are treated as tokens
        elif sensitivity == SensitivityClassification.PSEUDONYMIZED_SECRET:
            classified_type = ValueType.TOKEN
        elif UUID_PATTERN.match(val):
            classified_type = ValueType.UUID
        elif JWT_PATTERN.match(val):
            classified_type = ValueType.TOKEN
        elif is_iso_timestamp(val):
            classified_type = ValueType.TIMESTAMP
        elif PREFIXED_ID_PATTERN.match(val):
            classified_type = ValueType.IDENTIFIER
        elif HEX_TOKEN_PATTERN.match(val):
            classified_type = ValueType.TOKEN
        elif val.startswith(("http://", "https://")):
            classified_type = ValueType.URL
        elif val.isdigit() and len(val) <= 12:
            num = int(val)
            if num >= 1:
                classified_type = ValueType.NUMERIC_IDENTIFIER
            else:
                classified_type = ValueType.GENERIC_SCALAR
        elif len(val) >= 20 and calculate_shannon_entropy(val) >= 3.5:
            # High entropy long string -> token
            classified_type = ValueType.TOKEN
        elif candidate.value_type == ValueType.UNKNOWN:
            classified_type = ValueType.GENERIC_SCALAR

        # 3. Enrich metadata
        entropy = calculate_shannon_entropy(val)
        meta["entropy"] = round(entropy, 3)
        meta["length"] = len(val)

        return candidate.model_copy(
            update={
                "value_type": classified_type,
                "sensitivity": sensitivity,
                "structural_metadata": meta,
            }
        )

    @classmethod
    def classify_all(cls, candidates: List[DynamicValue]) -> List[DynamicValue]:
        """Classify a list of extracted candidate dynamic values."""
        return [cls.classify_value(c) for c in candidates]
