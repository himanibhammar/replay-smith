"""HTTP request body value extractor supporting JSON, form data, and raw text."""

import json
from typing import List, Optional

from replaysmith.engine.ingestion.models.request import RequestBody
from replaysmith.engine.rebinding.extractors.json_extractor import JSONExtractor
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue, SourceDirection, ValueType
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference


class RequestBodyExtractor:
    """Extracts candidate dynamic values from HTTP request payloads."""

    @classmethod
    def extract_from_body(
        cls,
        body: Optional[RequestBody],
        interaction_id: str,
        sequence_index: int,
    ) -> List[DynamicValue]:
        """Extract all candidate dynamic values from a RequestBody instance."""
        if body is None:
            return []

        results: List[DynamicValue] = []

        # 1. JSON payload
        if body.json_payload is not None:
            json_vals = JSONExtractor.extract_from_json(
                json_obj=body.json_payload,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                direction=SourceDirection.REQUEST,
            )
            results.extend(json_vals)

        # 2. Form data (application/x-www-form-urlencoded or multipart)
        elif body.form_data:
            for field_name, field_val in body.form_data.items():
                if field_val is None:
                    continue
                str_val = str(field_val).strip()
                if not str_val:
                    continue

                ref = ValueReference(
                    location_type=ReferenceLocationType.FORM_FIELD,
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    path=f"form[{field_name}]",
                    form_field_name=field_name,
                    raw_representation=f"{field_name}={str_val}",
                )
                results.append(
                    DynamicValue(
                        value_type=ValueType.UNKNOWN,
                        original_location=ref,
                        interaction_id=interaction_id,
                        sequence_index=sequence_index,
                        source_direction=SourceDirection.REQUEST,
                        extraction_method="form_field",
                        extracted_value=str_val,
                        structural_metadata={"form_field_name": field_name},
                    )
                )

        # 3. Raw text fallback
        elif body.raw_text and body.raw_text.strip():
            raw = body.raw_text.strip()
            parsed_as_json = False
            if raw.startswith(("{", "[")):
                try:
                    parsed = json.loads(raw)
                    json_vals = JSONExtractor.extract_from_json(
                        json_obj=parsed,
                        interaction_id=interaction_id,
                        sequence_index=sequence_index,
                        direction=SourceDirection.REQUEST,
                    )
                    results.extend(json_vals)
                    parsed_as_json = True
                except Exception:
                    parsed_as_json = False

            if not parsed_as_json and len(raw) <= 256 and "\n" not in raw:
                ref = ValueReference(
                    location_type=ReferenceLocationType.REQUEST_BODY,
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    path="body",
                    raw_representation=raw,
                )
                results.append(
                    DynamicValue(
                        value_type=ValueType.UNKNOWN,
                        original_location=ref,
                        interaction_id=interaction_id,
                        sequence_index=sequence_index,
                        source_direction=SourceDirection.REQUEST,
                        extraction_method="raw_request_body",
                        extracted_value=raw,
                        structural_metadata={"mime_type": body.mime_type},
                    )
                )

        return results
