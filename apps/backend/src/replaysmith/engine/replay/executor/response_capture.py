"""Capture, sanitize, and extract dynamic values from actual HTTP responses."""

import json
from typing import Any, Dict, List, Optional, Tuple
import httpx

from replaysmith.engine.ingestion.models.request import CookieItem, HeaderItem
from replaysmith.engine.ingestion.models.response import NormalizedResponse, ResponseBody
from replaysmith.engine.rebinding.extractors.response_extractor import ResponseValueExtractor
from replaysmith.engine.replay.executor.header_policy import HeaderPolicy
from replaysmith.engine.replay.models.interaction_result import InteractionStatus, ReplayInteractionResult


class ResponseCapture:
    """Processes raw HTTP responses into normalized representations and report telemetry."""

    @classmethod
    def capture(
        cls,
        interaction_id: str,
        sequence_index: int,
        method: str,
        url: str,
        request_headers: Dict[str, str],
        request_body_summary: Optional[Dict[str, Any]],
        raw_response: httpx.Response,
        duration_ms: float,
        expected_status_code: Optional[int],
        max_response_size_bytes: int = 5 * 1024 * 1024,
    ) -> Tuple[NormalizedResponse, ReplayInteractionResult, Dict[str, Any]]:
        """
        Convert httpx.Response to NormalizedResponse, build ReplayInteractionResult, and extract dynamic values.
        """
        # 1. Capture headers and cookies
        response_headers_list: List[HeaderItem] = []
        raw_headers_dict: Dict[str, str] = {}
        for k, v in raw_response.headers.multi_items():
            response_headers_list.append(HeaderItem(name=k, value=v))
            raw_headers_dict[k] = v

        response_cookies_list: List[CookieItem] = []
        for c_name, c_val in raw_response.cookies.items():
            response_cookies_list.append(CookieItem(name=c_name, value=c_val))

        # 2. Extract and bound body content
        content_bytes = raw_response.content[:max_response_size_bytes]
        mime_type = raw_response.headers.get("content-type", "")
        text_content: Optional[str] = None
        json_payload: Optional[Any] = None

        try:
            text_content = content_bytes.decode("utf-8", errors="replace")
            if "application/json" in mime_type.lower() or text_content.strip().startswith(("{", "[")):
                try:
                    json_payload = json.loads(text_content)
                except Exception:
                    json_payload = None
        except Exception:
            text_content = None

        norm_body = ResponseBody(
            mime_type=mime_type,
            raw_text=text_content,
            json_payload=json_payload,
            size_bytes=len(content_bytes),
        )

        norm_response = NormalizedResponse(
            status_code=raw_response.status_code,
            status_text=raw_response.reason_phrase,
            headers=response_headers_list,
            cookies=response_cookies_list,
            body=norm_body,
            mime_type=mime_type,
            body_size=len(content_bytes),
            time_ms=duration_ms,
            redirect_url=raw_response.headers.get("location"),
        )

        # 3. Dynamic value extraction from actual response
        dynamic_values = ResponseValueExtractor.extract(
            response=norm_response,
            interaction_id=interaction_id,
            sequence_index=sequence_index,
        )
        extracted_dict: Dict[str, Any] = {
            v.original_location.path: v.extracted_value for v in dynamic_values
        }

        # Also map leaf keys directly for convenience
        for v in dynamic_values:
            leaf_key = v.structural_metadata.get("leaf_key")
            if leaf_key and leaf_key not in extracted_dict:
                extracted_dict[leaf_key] = v.extracted_value

        # 4. Determine status and failure detail
        status_code = raw_response.status_code
        is_error = status_code >= 400
        interaction_status = InteractionStatus.FAILED if is_error else InteractionStatus.SUCCESS

        error_class = None
        error_detail = None
        if is_error:
            error_class = f"HTTP_{status_code}"
            # Extract error message if present in JSON payload or text
            if isinstance(json_payload, dict):
                detail_val = json_payload.get("detail")
                if isinstance(detail_val, dict):
                    error_detail = (
                        detail_val.get("message")
                        or detail_val.get("error")
                        or detail_val.get("error_code")
                    )
                else:
                    error_detail = detail_val

                if not error_detail:
                    error_detail = (
                        json_payload.get("message")
                        or json_payload.get("error")
                    )
            if not error_detail and text_content:
                error_detail = text_content[:256]

        # 5. Build sanitized summaries for report
        body_preview = (text_content[:256] + "...") if text_content and len(text_content) > 256 else text_content
        resp_body_summary: Dict[str, Any] = {
            "size_bytes": len(content_bytes),
            "mime_type": mime_type,
            "preview": body_preview,
        }

        result = ReplayInteractionResult(
            interaction_id=interaction_id,
            sequence_index=sequence_index,
            status=interaction_status,
            actual_method=method,
            actual_url=url,
            sanitized_request_headers=HeaderPolicy.sanitize_headers_for_report(request_headers),
            request_body_summary=request_body_summary,
            actual_status_code=status_code,
            sanitized_response_headers=HeaderPolicy.sanitize_headers_for_report(raw_headers_dict),
            response_body_summary=resp_body_summary,
            duration_ms=duration_ms,
            expected_status_code=expected_status_code,
            runtime_values_extracted=extracted_dict,
            error_classification=error_class,
            error_detail=str(error_detail) if error_detail else None,
        )

        return norm_response, result, extracted_dict
