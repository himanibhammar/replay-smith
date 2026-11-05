"""Aggregate dynamic value extractor for normalized HTTP responses."""

import json
from typing import List, Optional
from urllib.parse import urlparse

from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.rebinding.extractors.cookie_extractor import CookieExtractor
from replaysmith.engine.rebinding.extractors.header_extractor import HeaderExtractor
from replaysmith.engine.rebinding.extractors.json_extractor import JSONExtractor
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue, SourceDirection, ValueType
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference


class ResponseValueExtractor:
    """Extracts all dynamic candidate values produced by a single normalized HTTP response."""

    @classmethod
    def extract(
        cls,
        response: Optional[NormalizedResponse],
        interaction_id: str,
        sequence_index: int,
    ) -> List[DynamicValue]:
        """Traverse all response components (body, headers, cookies, redirect) to discover produced values."""
        if response is None:
            return []

        produced_values: List[DynamicValue] = []

        # 1. Extract from structured JSON body or parseable raw text
        if response.body:
            if response.body.json_payload is not None:
                json_vals = JSONExtractor.extract_from_json(
                    json_obj=response.body.json_payload,
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    direction=SourceDirection.RESPONSE,
                )
                produced_values.extend(json_vals)
            elif response.body.raw_text and response.body.raw_text.strip():
                raw = response.body.raw_text.strip()
                # Attempt to parse raw text as JSON if mime_type or content indicates JSON
                parsed_as_json = False
                if raw.startswith(("{", "[")):
                    try:
                        parsed = json.loads(raw)
                        json_vals = JSONExtractor.extract_from_json(
                            json_obj=parsed,
                            interaction_id=interaction_id,
                            sequence_index=sequence_index,
                            direction=SourceDirection.RESPONSE,
                        )
                        produced_values.extend(json_vals)
                        parsed_as_json = True
                    except Exception:
                        parsed_as_json = False

                if not parsed_as_json and len(raw) <= 256 and "\n" not in raw:
                    # Single scalar plain text response (e.g. plain UUID or token)
                    ref = ValueReference(
                        location_type=ReferenceLocationType.RESPONSE_BODY,
                        interaction_id=interaction_id,
                        sequence_index=sequence_index,
                        path="body",
                        raw_representation=raw,
                    )
                    produced_values.append(
                        DynamicValue(
                            value_type=ValueType.UNKNOWN,
                            original_location=ref,
                            interaction_id=interaction_id,
                            sequence_index=sequence_index,
                            source_direction=SourceDirection.RESPONSE,
                            extraction_method="raw_response_body",
                            extracted_value=raw,
                            structural_metadata={"mime_type": response.body.mime_type},
                        )
                    )

        # 2. Extract from response headers
        if response.headers:
            header_vals = HeaderExtractor.extract_from_headers(
                headers=response.headers,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                direction=SourceDirection.RESPONSE,
            )
            produced_values.extend(header_vals)

        # 3. Extract from response cookies (Set-Cookie)
        if response.cookies:
            cookie_vals = CookieExtractor.extract_from_cookies(
                cookies=response.cookies,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                direction=SourceDirection.RESPONSE,
            )
            produced_values.extend(cookie_vals)

        # 4. Extract from redirect_url if present and not already captured
        if response.redirect_url:
            p = urlparse(response.redirect_url)
            segments = [s for s in p.path.strip("/").split("/") if s]
            if segments:
                last_seg = segments[-1]
                # Avoid duplicate if Location header already extracted it
                already_captured = any(
                    v.extracted_value == last_seg for v in produced_values
                )
                if not already_captured and (len(last_seg) >= 2 and not last_seg.isdigit() or len(last_seg) >= 4):
                    ref = ValueReference(
                        location_type=ReferenceLocationType.RESPONSE_HEADER,
                        interaction_id=interaction_id,
                        sequence_index=sequence_index,
                        path=f"redirect_url#/path/{len(segments)-1}",
                        header_name="Location",
                        segment_index=len(segments) - 1,
                        raw_representation=response.redirect_url,
                    )
                    produced_values.append(
                        DynamicValue(
                            value_type=ValueType.IDENTIFIER,
                            original_location=ref,
                            interaction_id=interaction_id,
                            sequence_index=sequence_index,
                            source_direction=SourceDirection.RESPONSE,
                            extraction_method="redirect_url_path_segment",
                            extracted_value=last_seg,
                            structural_metadata={"segment_index": len(segments) - 1},
                        )
                    )

        return produced_values
