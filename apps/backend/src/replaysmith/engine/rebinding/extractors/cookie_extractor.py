"""Cookie value candidate extractor for HTTP requests and responses."""

from typing import List
from replaysmith.engine.ingestion.models.request import CookieItem
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue, SourceDirection, ValueType
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference

SESSION_COOKIE_NAMES = {
    "session",
    "session_id",
    "sessionid",
    "sid",
    "phpsessid",
    "jsessionid",
    "connect.sid",
    "auth_token",
    "access_token",
    "jwt",
    "token",
}


class CookieExtractor:
    """Extracts candidate dynamic values, session identifiers, and tokens from HTTP cookies."""

    @classmethod
    def extract_from_cookies(
        cls,
        cookies: List[CookieItem],
        interaction_id: str,
        sequence_index: int,
        direction: SourceDirection,
    ) -> List[DynamicValue]:
        """Inspect cookies and extract candidate dynamic identifiers."""
        results: List[DynamicValue] = []

        for c in cookies:
            c_name = c.name.strip()
            c_val = c.value.strip()
            if not c_val:
                continue

            ref = ValueReference(
                location_type=ReferenceLocationType.COOKIE,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                path=c_name,
                cookie_name=c_name,
                raw_representation=f"{c_name}={c_val}",
            )

            is_session = c_name.lower() in SESSION_COOKIE_NAMES or any(
                part in c_name.lower() for part in ("session", "token", "auth")
            )
            v_type = ValueType.SESSION_IDENTIFIER if is_session else ValueType.COOKIE

            results.append(
                DynamicValue(
                    value_type=v_type,
                    original_location=ref,
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    source_direction=direction,
                    extraction_method="cookie",
                    extracted_value=c_val,
                    structural_metadata={
                        "cookie_name": c_name,
                        "path": c.path,
                        "domain": c.domain,
                        "http_only": c.http_only,
                        "secure": c.secure,
                    },
                )
            )

        return results
