"""URL path segment and query parameter value extractor."""

from typing import Dict, List, Optional
from urllib.parse import urlparse

from replaysmith.engine.ingestion.models.request import QueryParamItem
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue, SourceDirection, ValueType
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference


class URLExtractor:
    """Extracts candidate dynamic values from URL path segments and query parameters."""

    @classmethod
    def extract_path_segments(
        cls,
        path: str,
        interaction_id: str,
        sequence_index: int,
        direction: SourceDirection = SourceDirection.REQUEST,
    ) -> List[DynamicValue]:
        """Split URL path into segments and identify potential dynamic identifiers."""
        results: List[DynamicValue] = []
        raw_segments = [s for s in path.strip("/").split("/") if s]

        for idx, segment in enumerate(raw_segments):
            clean_seg = segment.strip()
            if not clean_seg:
                continue

            ref = ValueReference(
                location_type=ReferenceLocationType.URL_PATH_SEGMENT,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                path=f"/path/{idx}",
                segment_index=idx,
                raw_representation=clean_seg,
            )

            # Heuristic initial classification - refined later by ValueClassifier
            v_type = ValueType.IDENTIFIER if (clean_seg.isdigit() or len(clean_seg) >= 3) else ValueType.UNKNOWN

            results.append(
                DynamicValue(
                    value_type=v_type,
                    original_location=ref,
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    source_direction=direction,
                    extraction_method="url_path_segment",
                    extracted_value=clean_seg,
                    structural_metadata={
                        "segment_index": idx,
                        "total_segments": len(raw_segments),
                        "full_path": path,
                    },
                )
            )

        return results

    @classmethod
    def extract_query_params(
        cls,
        query_params: List[QueryParamItem],
        interaction_id: str,
        sequence_index: int,
        direction: SourceDirection = SourceDirection.REQUEST,
    ) -> List[DynamicValue]:
        """Extract dynamic values from query parameters, disambiguating repeated keys by occurrence."""
        results: List[DynamicValue] = []
        key_occurrences: Dict[str, int] = {}

        for item in query_params:
            key = item.name.strip()
            val = item.value.strip()
            if not val:
                continue

            occurrence = key_occurrences.get(key, 0)
            key_occurrences[key] = occurrence + 1

            ref = ValueReference(
                location_type=ReferenceLocationType.QUERY_PARAM,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                path=f"query[{key}:{occurrence}]",
                query_param_name=key,
                query_param_occurrence=occurrence,
                raw_representation=f"{key}={val}",
            )

            results.append(
                DynamicValue(
                    value_type=ValueType.UNKNOWN,
                    original_location=ref,
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    source_direction=direction,
                    extraction_method="query_param",
                    extracted_value=val,
                    structural_metadata={
                        "query_param_name": key,
                        "occurrence_index": occurrence,
                    },
                )
            )

        return results
