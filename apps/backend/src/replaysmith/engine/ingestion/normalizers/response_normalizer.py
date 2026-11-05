"""Normalization logic for HTTP responses."""

from typing import List, Optional
from replaysmith.engine.ingestion.models.request import HeaderItem
from replaysmith.engine.ingestion.models.response import NormalizedResponse


class ResponseNormalizer:
    """Normalizes recorded HTTP responses into canonical representation."""

    @classmethod
    def normalize(
        cls,
        response: Optional[NormalizedResponse],
        warnings: Optional[List[str]] = None,
        seq_idx: int = 0,
    ) -> Optional[NormalizedResponse]:
        """Standardize headers, status codes, and incomplete flags."""
        if response is None:
            return None
        if warnings is None:
            warnings = []

        # Clean headers
        normalized_headers = [
            HeaderItem(name=h.name.strip(), value=h.value.strip())
            for h in response.headers
        ]

        # Status validation check
        if response.status_code <= 0 and not response.is_incomplete:
            warnings.append(
                f"Interaction #{seq_idx} response status is {response.status_code}; marked incomplete."
            )
            return response.model_copy(
                update={"headers": normalized_headers, "is_incomplete": True}
            )

        return response.model_copy(update={"headers": normalized_headers})
