"""Aggregate dynamic value extractor for normalized HTTP requests."""

from typing import List, Optional

from replaysmith.engine.ingestion.models.request import NormalizedRequest
from replaysmith.engine.rebinding.extractors.body_extractor import RequestBodyExtractor
from replaysmith.engine.rebinding.extractors.cookie_extractor import CookieExtractor
from replaysmith.engine.rebinding.extractors.header_extractor import HeaderExtractor
from replaysmith.engine.rebinding.extractors.url_extractor import URLExtractor
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue, SourceDirection


class RequestValueExtractor:
    """Extracts all dynamic candidate values consumed or referenced by an HTTP request."""

    @classmethod
    def extract(
        cls,
        request: Optional[NormalizedRequest],
        interaction_id: str,
        sequence_index: int,
    ) -> List[DynamicValue]:
        """Traverse URL path, query params, headers, cookies, and payload of a request."""
        if request is None:
            return []

        consumed_values: List[DynamicValue] = []

        # 1. URL path segments
        if request.path:
            path_vals = URLExtractor.extract_path_segments(
                path=request.path,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                direction=SourceDirection.REQUEST,
            )
            consumed_values.extend(path_vals)

        # 2. URL query parameters (preserving multiple occurrences)
        if request.query_params:
            query_vals = URLExtractor.extract_query_params(
                query_params=request.query_params,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                direction=SourceDirection.REQUEST,
            )
            consumed_values.extend(query_vals)

        # 3. Request headers (Authorization, X-*, etc.)
        if request.headers:
            header_vals = HeaderExtractor.extract_from_headers(
                headers=request.headers,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                direction=SourceDirection.REQUEST,
            )
            consumed_values.extend(header_vals)

        # 4. Request cookies
        if request.cookies:
            cookie_vals = CookieExtractor.extract_from_cookies(
                cookies=request.cookies,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                direction=SourceDirection.REQUEST,
            )
            consumed_values.extend(cookie_vals)

        # 5. Request body (JSON, form data, or raw text)
        if request.body:
            body_vals = RequestBodyExtractor.extract_from_body(
                body=request.body,
                interaction_id=interaction_id,
                sequence_index=sequence_index,
            )
            consumed_values.extend(body_vals)

        return consumed_values
