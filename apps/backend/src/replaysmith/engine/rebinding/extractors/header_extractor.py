"""Header value candidate extractor for HTTP requests and responses."""

from typing import List, Optional
from urllib.parse import urlparse
from replaysmith.engine.ingestion.models.request import HeaderItem
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue, SourceDirection, ValueType
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference


class HeaderExtractor:
    """Extracts candidate dynamic values, tokens, and pointers from HTTP headers."""

    @classmethod
    def extract_from_headers(
        cls,
        headers: List[HeaderItem],
        interaction_id: str,
        sequence_index: int,
        direction: SourceDirection,
    ) -> List[DynamicValue]:
        """Inspect headers and extract candidate dynamic identifiers, tokens, and paths."""
        results: List[DynamicValue] = []
        loc_type = (
            ReferenceLocationType.REQUEST_HEADER
            if direction == SourceDirection.REQUEST
            else ReferenceLocationType.RESPONSE_HEADER
        )

        for h in headers:
            h_name = h.name.strip()
            h_val = h.value.strip()
            if not h_val:
                continue

            h_lower = h_name.lower()

            # Ignore generic protocol headers that never hold domain identifiers
            if h_lower in {
                "content-type",
                "content-length",
                "host",
                "accept",
                "accept-encoding",
                "accept-language",
                "connection",
                "user-agent",
                "cache-control",
                "pragma",
                "sec-ch-ua",
                "sec-fetch-dest",
                "sec-fetch-mode",
                "sec-fetch-site",
            }:
                continue

            # 1. Bearer / Token Authentication headers
            if h_lower == "authorization":
                token_val = h_val
                method_name = "header_full"
                if h_val.lower().startswith("bearer "):
                    token_val = h_val[7:].strip()
                    method_name = "header_bearer"
                elif h_val.lower().startswith("basic "):
                    token_val = h_val[6:].strip()
                    method_name = "header_basic"

                ref = ValueReference(
                    location_type=loc_type,
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    path=h_name,
                    header_name=h_name,
                    raw_representation=h_val,
                )
                results.append(
                    DynamicValue(
                        value_type=ValueType.TOKEN,
                        original_location=ref,
                        interaction_id=interaction_id,
                        sequence_index=sequence_index,
                        source_direction=direction,
                        extraction_method=method_name,
                        extracted_value=token_val,
                        structural_metadata={"header_name": h_name, "auth_scheme": method_name},
                    )
                )
                continue

            # 2. Location redirect headers (Response)
            if h_lower == "location":
                ref = ValueReference(
                    location_type=loc_type,
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    path=h_name,
                    header_name=h_name,
                    raw_representation=h_val,
                )
                results.append(
                    DynamicValue(
                        value_type=ValueType.URL,
                        original_location=ref,
                        interaction_id=interaction_id,
                        sequence_index=sequence_index,
                        source_direction=direction,
                        extraction_method="header_location",
                        extracted_value=h_val,
                        structural_metadata={"header_name": h_name},
                    )
                )

                # Also extract terminal segment from Location URL if applicable (e.g. /orders/ord_123 -> ord_123)
                p = urlparse(h_val)
                segments = [s for s in p.path.strip("/").split("/") if s]
                if segments:
                    last_seg = segments[-1]
                    if len(last_seg) >= 2 and not last_seg.isdigit() or len(last_seg) >= 4:
                        seg_ref = ValueReference(
                            location_type=loc_type,
                            interaction_id=interaction_id,
                            sequence_index=sequence_index,
                            path=f"{h_name}#/path/{len(segments)-1}",
                            header_name=h_name,
                            segment_index=len(segments) - 1,
                            raw_representation=h_val,
                        )
                        results.append(
                            DynamicValue(
                                value_type=ValueType.IDENTIFIER,
                                original_location=seg_ref,
                                interaction_id=interaction_id,
                                sequence_index=sequence_index,
                                source_direction=direction,
                                extraction_method="header_location_path_segment",
                                extracted_value=last_seg,
                                structural_metadata={"header_name": h_name, "segment_index": len(segments) - 1},
                            )
                        )
                continue

            # 3. Custom / Token Headers (e.g., X-Session-ID, X-Auth-Token, ETag, etc.)
            ref = ValueReference(
                location_type=loc_type,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                path=h_name,
                header_name=h_name,
                raw_representation=h_val,
            )
            # Remove quotes around ETags if present
            clean_val = h_val.strip('"')
            results.append(
                DynamicValue(
                    value_type=ValueType.UNKNOWN,
                    original_location=ref,
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    source_direction=direction,
                    extraction_method="header_custom",
                    extracted_value=clean_val,
                    structural_metadata={"header_name": h_name},
                )
            )

        return results
