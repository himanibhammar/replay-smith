"""Canonical placeholder formatting and parsing for dynamic dependencies."""

import re
from typing import Any, Dict, Optional

from replaysmith.engine.rebinding.models.dynamic_value import (
    DynamicValue,
    SensitivityClassification,
    SourceDirection,
)
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType

# Placeholder matching regexes
# Matches {{secret.name}} or {{value.<uuid>.response.<location>}}
PLACEHOLDER_REGEX = re.compile(r"\{\{([a-zA-Z0-9_\.\#\[\]\:\/\-]+)\}\}")


class ParsedPlaceholder:
    """Structured representation of a parsed placeholder token."""

    def __init__(
        self,
        raw_expression: str,
        is_secret: bool = False,
        secret_key: Optional[str] = None,
        producer_id: Optional[str] = None,
        target_component: Optional[str] = None,
        target_path: Optional[str] = None,
    ):
        self.raw_expression = raw_expression
        self.is_secret = is_secret
        self.secret_key = secret_key
        self.producer_id = producer_id
        self.target_component = target_component
        self.target_path = target_path

    def __repr__(self) -> str:
        return f"<ParsedPlaceholder {self.raw_expression}>"


class PlaceholderManager:
    """Generates and parses safe placeholder expressions."""

    @classmethod
    def generate_placeholder(
        cls,
        producer: DynamicValue,
        secret_alias: Optional[str] = None,
        classification: Optional[Any] = None,
    ) -> str:
        """Format a canonical placeholder string according to producer location and sensitivity."""
        # 1. Protected credentials use {{secret.*}}
        class_val = getattr(classification, "value", str(classification or ""))
        if (
            class_val == "PROTECTED_CREDENTIAL"
            or producer.sensitivity == SensitivityClassification.PSEUDONYMIZED_SECRET
            or producer.source_direction == SourceDirection.REQUEST
        ):
            key_name = (
                secret_alias
                or producer.original_location.header_name
                or producer.original_location.cookie_name
                or producer.structural_metadata.get("leaf_key")
                or "auth_token"
            ).lower().replace("-", "_")
            return f"{{{{secret.{key_name}}}}}"

        # 2. Ordinary dynamic values use {{value.<producer_id>.response.<location>}}
        pid = producer.interaction_id
        loc = producer.original_location

        if loc.location_type == ReferenceLocationType.JSON_POINTER:
            pointer = loc.path if loc.path.startswith("#") else f"#{loc.path}"
            return f"{{{{value.{pid}.response.body{pointer}}}}}"
        elif loc.location_type in (
            ReferenceLocationType.RESPONSE_HEADER,
            ReferenceLocationType.REQUEST_HEADER,
        ):
            header = loc.header_name or loc.path
            return f"{{{{value.{pid}.response.header[{header}]}}}}"
        elif loc.location_type == ReferenceLocationType.COOKIE:
            cookie = loc.cookie_name or loc.path
            return f"{{{{value.{pid}.response.cookie[{cookie}]}}}}"
        elif loc.location_type == ReferenceLocationType.URL_PATH_SEGMENT:
            seg = loc.segment_index if loc.segment_index is not None else 0
            return f"{{{{value.{pid}.response.path[{seg}]}}}}"
        elif loc.location_type == ReferenceLocationType.QUERY_PARAM:
            q_name = loc.query_param_name or loc.path
            occ = loc.query_param_occurrence
            return f"{{{{value.{pid}.response.query[{q_name}:{occ}]}}}}"
        elif loc.location_type == ReferenceLocationType.FORM_FIELD:
            f_name = loc.form_field_name or loc.path
            return f"{{{{value.{pid}.response.form[{f_name}]}}}}"
        else:
            return f"{{{{value.{pid}.response.body}}}}"

    @classmethod
    def is_placeholder(cls, s: str) -> bool:
        """Check if a string is a template placeholder."""
        return bool(PLACEHOLDER_REGEX.fullmatch(s.strip()))

    @classmethod
    def parse_placeholder(cls, token: str) -> Optional[ParsedPlaceholder]:
        """Parse a placeholder string into its component parts."""
        clean = token.strip()
        match = PLACEHOLDER_REGEX.match(clean)
        if not match:
            return None

        inner = match.group(1)

        # 1. Secret placeholder: secret.<name>
        if inner.startswith("secret."):
            secret_key = inner[7:]
            return ParsedPlaceholder(
                raw_expression=clean,
                is_secret=True,
                secret_key=secret_key,
            )

        # 2. Value placeholder: value.<producer_id>.response.<component>
        # e.g.: value.uuid.response.body#/order_id
        # e.g.: value.uuid.response.header[Authorization]
        # e.g.: value.uuid.response.cookie[session_id]
        # e.g.: value.uuid.response.path[1]
        parts = inner.split(".", 3)
        if len(parts) >= 4 and parts[0] == "value" and parts[2] == "response":
            producer_id = parts[1]
            rest = parts[3]

            if rest.startswith("body"):
                target_path = rest[4:]  # e.g. '#/order_id' or ''
                return ParsedPlaceholder(
                    raw_expression=clean,
                    producer_id=producer_id,
                    target_component="body",
                    target_path=target_path,
                )
            elif "[" in rest and rest.endswith("]"):
                bracket_idx = rest.index("[")
                component = rest[:bracket_idx]
                target_path = rest[bracket_idx + 1 : -1]
                return ParsedPlaceholder(
                    raw_expression=clean,
                    producer_id=producer_id,
                    target_component=component,
                    target_path=target_path,
                )

        return ParsedPlaceholder(raw_expression=clean, target_component="unknown")
