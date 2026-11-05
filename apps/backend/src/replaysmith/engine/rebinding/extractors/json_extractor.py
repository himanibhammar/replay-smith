"""RFC 6901 compliant JSON Pointer extractor for nested JSON bodies and structures."""

from typing import Any, Dict, List, Tuple
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue, SourceDirection, ValueType
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference


def escape_json_pointer_token(token: str) -> str:
    """Escape a JSON Pointer token according to RFC 6901 (~ -> ~0, / -> ~1)."""
    return str(token).replace("~", "~0").replace("/", "~1")


class JSONExtractor:
    """Traverses arbitrary JSON structures and extracts all scalar dynamic value candidates with exact JSON Pointers."""

    @classmethod
    def extract_from_json(
        cls,
        json_obj: Any,
        interaction_id: str,
        sequence_index: int,
        direction: SourceDirection,
        current_pointer: str = "#",
        depth: int = 0,
        max_depth: int = 32,
    ) -> List[DynamicValue]:
        """Recursively walk JSON object/array and extract primitive scalar values."""
        if depth > max_depth or json_obj is None:
            return []

        results: List[DynamicValue] = []

        if isinstance(json_obj, dict):
            for key, value in json_obj.items():
                escaped_key = escape_json_pointer_token(key)
                child_pointer = f"{current_pointer}/{escaped_key}"
                results.extend(
                    cls.extract_from_json(
                        value,
                        interaction_id=interaction_id,
                        sequence_index=sequence_index,
                        direction=direction,
                        current_pointer=child_pointer,
                        depth=depth + 1,
                        max_depth=max_depth,
                    )
                )
        elif isinstance(json_obj, list):
            for idx, item in enumerate(json_obj):
                child_pointer = f"{current_pointer}/{idx}"
                results.extend(
                    cls.extract_from_json(
                        item,
                        interaction_id=interaction_id,
                        sequence_index=sequence_index,
                        direction=direction,
                        current_pointer=child_pointer,
                        depth=depth + 1,
                        max_depth=max_depth,
                    )
                )
        elif isinstance(json_obj, (str, int, float, bool)):
            # Leaf scalar value
            str_val = str(json_obj).strip()
            # Omit trivial booleans or empty strings from value correlation
            if not str_val or isinstance(json_obj, bool):
                return []

            loc_type = ReferenceLocationType.JSON_POINTER
            ref = ValueReference(
                location_type=loc_type,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                path=current_pointer,
                raw_representation=str_val,
            )

            # Extract leaf key or index for metadata
            leaf_name = current_pointer.split("/")[-1] if "/" in current_pointer else ""
            meta: Dict[str, Any] = {
                "json_pointer": current_pointer,
                "leaf_key": leaf_name,
                "original_type": type(json_obj).__name__,
                "length": len(str_val),
            }

            candidate = DynamicValue(
                value_type=ValueType.UNKNOWN,  # To be classified by ValueClassifier
                original_location=ref,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                source_direction=direction,
                extraction_method="json_pointer",
                extracted_value=str_val,
                structural_metadata=meta,
            )
            results.append(candidate)

        return results
