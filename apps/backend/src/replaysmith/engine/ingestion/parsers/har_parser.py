"""HAR 1.2 network traffic archive parser."""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import parse_qs, urlparse
import uuid
from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.metadata import WorkflowMetadata
from replaysmith.engine.ingestion.models.request import (
    CookieItem,
    HeaderItem,
    NormalizedRequest,
    QueryParamItem,
    RequestBody,
)
from replaysmith.engine.ingestion.models.response import NormalizedResponse, ResponseBody
from replaysmith.engine.ingestion.parsers.base import BaseTrafficParser, ParseResult

logger = logging.getLogger("replaysmith.ingestion.har")


class HAR12Parser(BaseTrafficParser):
    """Parser for HTTP Archive (HAR) 1.2 and 1.1 formatted network traces."""

    STATIC_EXTENSIONS = (
        ".css", ".js", ".mjs", ".png", ".jpg", ".jpeg", ".gif",
        ".svg", ".webp", ".ico", ".woff", ".woff2", ".ttf", ".eot",
        ".mp4", ".webm", ".map",
    )

    def parse(self, source: Union[str, bytes, Dict[str, Any]], **kwargs: Any) -> ParseResult:
        """Parse raw HAR content into structured interactions."""
        result = ParseResult()

        # 1. Parse JSON payload
        data = self._load_har_json(source, result)
        if not data:
            return result

        # 2. Validate HAR top-level envelope
        log_obj = self._validate_envelope(data, result)
        if log_obj is None:
            return result

        # 3. Extract Recorder Metadata
        result.metadata = self._extract_metadata(log_obj)

        # 4. Parse log.entries
        entries = log_obj.get("entries")
        if entries is None:
            result.errors.append("HAR 'log' object is missing the required 'entries' field.")
            return result

        if not isinstance(entries, list):
            result.errors.append(f"HAR 'log.entries' must be an array, got '{type(entries).__name__}'.")
            return result

        if len(entries) == 0:
            result.errors.append("HAR archive contains zero entries.")
            return result

        # 5. Process entries in preserved order
        host_frequency: Dict[str, int] = {}

        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                result.warnings.append(f"Entry #{idx} skipped: expected JSON object, got {type(entry).__name__}.")
                continue

            try:
                interaction, host = self._parse_single_entry(entry, idx, result)
                if interaction:
                    result.interactions.append(interaction)
                    if host:
                        host_frequency[host] = host_frequency.get(host, 0) + 1
            except Exception as exc:
                logger.warning("Failed parsing HAR entry #%d: %s", idx, exc, exc_info=True)
                result.warnings.append(f"Entry #{idx} failed with unhandled error: {exc}")

        # 6. Infer Primary Target Origin
        if host_frequency:
            dominant_host = max(host_frequency.items(), key=lambda kv: kv[1])[0]
            result.target_origin = dominant_host

        return result

    def _load_har_json(
        self, source: Union[str, bytes, Dict[str, Any]], result: ParseResult
    ) -> Optional[Dict[str, Any]]:
        """Safely decode source input into a Python dictionary."""
        if isinstance(source, dict):
            return source

        if isinstance(source, bytes):
            try:
                decoded = source.decode("utf-8")
            except UnicodeDecodeError as exc:
                result.errors.append(f"Failed to decode HAR as UTF-8: {exc}")
                return None
        elif isinstance(source, str):
            decoded = source
        else:
            result.errors.append(f"Unsupported HAR source type: '{type(source).__name__}'. Expected str, bytes, or dict.")
            return None

        if not decoded.strip():
            result.errors.append("HAR file is empty.")
            return None

        try:
            parsed = json.loads(decoded)
            if not isinstance(parsed, dict):
                result.errors.append(f"HAR root must be a JSON object, got '{type(parsed).__name__}'.")
                return None
            return parsed
        except json.JSONDecodeError as exc:
            result.errors.append(f"Malformed JSON in HAR archive at line {exc.lineno}, column {exc.colno}: {exc.msg}")
            return None

    def _validate_envelope(self, data: Dict[str, Any], result: ParseResult) -> Optional[Dict[str, Any]]:
        """Verify the mandatory 'log' top-level container."""
        log_obj = data.get("log")
        if not log_obj or not isinstance(log_obj, dict):
            result.errors.append("Missing or invalid 'log' root container in HAR specification.")
            return None

        version = str(log_obj.get("version", "1.2")).strip()
        if version not in ("1.1", "1.2"):
            result.warnings.append(
                f"HAR version '{version}' is unrecognized. Parsing with standard HAR 1.2 rules."
            )

        return log_obj

    def _extract_metadata(self, log_obj: Dict[str, Any]) -> WorkflowMetadata:
        """Extract creator and browser client metadata."""
        creator_info = log_obj.get("creator") or {}
        browser_info = log_obj.get("browser") or {}

        creator_name = creator_info.get("name")
        creator_ver = creator_info.get("version")
        creator_str = f"{creator_name} {creator_ver}".strip() if creator_name else None

        browser_name = browser_info.get("name")
        browser_ver = browser_info.get("version")

        return WorkflowMetadata(
            creator=creator_str,
            browser=browser_name,
            browser_version=browser_ver,
            extra={
                "comment": log_obj.get("comment"),
                "pages": log_obj.get("pages"),
            },
        )

    def _parse_single_entry(
        self, entry: Dict[str, Any], index: int, result: ParseResult
    ) -> Tuple[Optional[NormalizedInteraction], Optional[str]]:
        """Parse a single entry into a NormalizedInteraction."""
        req_raw = entry.get("request")
        if not req_raw or not isinstance(req_raw, dict):
            result.warnings.append(f"Entry #{index} lacks required 'request' object; entry skipped.")
            return None, None

        raw_url = str(req_raw.get("url", "")).strip()
        if not raw_url:
            result.warnings.append(f"Entry #{index} request lacks a valid URL; entry skipped.")
            return None, None

        # Parse URL components
        parsed_url = urlparse(raw_url)
        if not parsed_url.scheme or not parsed_url.netloc:
            result.warnings.append(f"Entry #{index} has unparseable or relative URL: '{raw_url}'.")
            return None, None

        scheme = parsed_url.scheme.lower()
        host = parsed_url.hostname or parsed_url.netloc
        port = parsed_url.port
        path = parsed_url.path or "/"

        # Parse Request Method
        method = str(req_raw.get("method", "GET")).upper().strip()

        # Parse Timestamp
        timestamp = self._parse_iso_datetime(entry.get("startedDateTime"), result, index)

        # Parse Latency
        duration_raw = entry.get("time")
        duration_ms = float(duration_raw) if duration_raw is not None and duration_raw >= 0 else None

        # Parse Request Query Parameters
        query_params = self._extract_query_params(req_raw, parsed_url)

        # Parse Request Headers & Cookies
        headers = self._extract_headers(req_raw.get("headers"))
        cookies = self._extract_cookies(req_raw.get("cookies"))

        # Parse Request Body
        body, req_mime = self._extract_request_body(req_raw.get("postData"), result, index)

        # Form NormalizedRequest
        request_obj = NormalizedRequest(
            request_id=str(uuid.uuid4()),
            sequence_index=index,
            method=method,
            original_url=raw_url,
            normalized_url=self._build_normalized_url(scheme, host, port, path, query_params),
            url_scheme=scheme,
            host=host,
            port=port,
            path=path,
            query_params=query_params,
            headers=headers,
            cookies=cookies,
            body=body,
            mime_type=req_mime or self._extract_mime_from_headers(headers),
            timestamp=timestamp,
            duration_ms=duration_ms,
            initiator=entry.get("_initiator") or req_raw.get("initiator"),
            correlation_id=entry.get("connection") or entry.get("pageref"),
        )

        # Parse Response
        response_raw = entry.get("response")
        response_obj = self._parse_response(response_raw, duration_ms, result, index)

        # Classify as API call or static asset
        is_api = self._classify_is_api_call(request_obj, response_obj)

        interaction = NormalizedInteraction(
            interaction_id=str(uuid.uuid4()),
            sequence_index=index,
            request=request_obj,
            response=response_obj,
            duration_ms=duration_ms,
            is_api_call=is_api,
        )

        origin_base = f"{scheme}://{host}"
        if port and port not in (80, 443):
            origin_base = f"{origin_base}:{port}"

        return interaction, origin_base

    def _parse_iso_datetime(
        self, dt_raw: Optional[str], result: ParseResult, index: int
    ) -> datetime:
        """Parse ISO-8601 timestamp with fallback."""
        if dt_raw:
            try:
                # Replace 'Z' with +00:00 for robust fromisoformat parsing
                cleaned = dt_raw.replace("Z", "+00:00")
                return datetime.fromisoformat(cleaned)
            except ValueError:
                result.warnings.append(
                    f"Entry #{index} has invalid timestamp '{dt_raw}'; using current UTC time."
                )

        return datetime.now(timezone.utc)

    def _extract_query_params(
        self, req_raw: Dict[str, Any], parsed_url: Any
    ) -> List[QueryParamItem]:
        """Extract query params from HAR queryString and URL search query."""
        params: List[QueryParamItem] = []
        har_qs = req_raw.get("queryString")

        if isinstance(har_qs, list) and len(har_qs) > 0:
            for item in har_qs:
                if isinstance(item, dict) and "name" in item:
                    params.append(
                        QueryParamItem(
                            name=str(item["name"]),
                            value=str(item.get("value", "")),
                        )
                    )
            return params

        # Fallback to URL query string
        if parsed_url.query:
            parsed_dict = parse_qs(parsed_url.query, keep_blank_values=True)
            for key, values in parsed_dict.items():
                for val in values:
                    params.append(QueryParamItem(name=key, value=val))

        return params

    def _extract_headers(self, headers_raw: Any) -> List[HeaderItem]:
        """Extract headers list preserving exact duplicates."""
        headers: List[HeaderItem] = []
        if isinstance(headers_raw, list):
            for h in headers_raw:
                if isinstance(h, dict) and "name" in h:
                    headers.append(
                        HeaderItem(
                            name=str(h["name"]).strip(),
                            value=str(h.get("value", "")),
                        )
                    )
        return headers

    def _extract_cookies(self, cookies_raw: Any) -> List[CookieItem]:
        """Extract cookies list."""
        cookies: List[CookieItem] = []
        if isinstance(cookies_raw, list):
            for c in cookies_raw:
                if isinstance(c, dict) and "name" in c:
                    cookies.append(
                        CookieItem(
                            name=str(c["name"]),
                            value=str(c.get("value", "")),
                            path=c.get("path"),
                            domain=c.get("domain"),
                            expires=str(c["expires"]) if c.get("expires") is not None else None,
                            http_only=bool(c.get("httpOnly", False)),
                            secure=bool(c.get("secure", False)),
                        )
                    )
        return cookies

    def _extract_request_body(
        self, post_data: Optional[Dict[str, Any]], result: ParseResult, index: int
    ) -> Tuple[Optional[RequestBody], Optional[str]]:
        """Decode and parse request body across JSON, form, text, or binary."""
        if not post_data or not isinstance(post_data, dict):
            return None, None

        mime_type = post_data.get("mimeType", "").lower().split(";")[0].strip()
        raw_text = post_data.get("text")
        params = post_data.get("params")

        json_payload: Optional[Any] = None
        form_data: Optional[Dict[str, Any]] = None
        is_binary = False
        size_bytes = len(raw_text.encode("utf-8")) if raw_text else 0

        # Try JSON parsing
        if "json" in mime_type or (raw_text and raw_text.strip().startswith(("{", "["))):
            if raw_text:
                try:
                    json_payload = json.loads(raw_text)
                except json.JSONDecodeError:
                    result.warnings.append(
                        f"Entry #{index} has JSON MIME type '{mime_type}' but text failed JSON parsing."
                    )

        # Try form-urlencoded or multipart parsing
        if "form" in mime_type or "multipart" in mime_type:
            if params and isinstance(params, list):
                form_data = {
                    str(p["name"]): str(p.get("value", ""))
                    for p in params
                    if isinstance(p, dict) and "name" in p
                }
            elif raw_text:
                parsed_form = parse_qs(raw_text, keep_blank_values=True)
                form_data = {k: v[0] if len(v) == 1 else v for k, v in parsed_form.items()}

        body = RequestBody(
            mime_type=mime_type or None,
            raw_text=raw_text,
            json_payload=json_payload,
            form_data=form_data,
            is_binary=is_binary,
            size_bytes=size_bytes,
            encoding=post_data.get("encoding"),
        )
        return body, mime_type or None

    def _parse_response(
        self,
        res_raw: Optional[Dict[str, Any]],
        duration_ms: Optional[float],
        result: ParseResult,
        index: int,
    ) -> Optional[NormalizedResponse]:
        """Parse HTTP response structure with support for incomplete entries."""
        if not res_raw or not isinstance(res_raw, dict):
            return NormalizedResponse(
                status_code=0,
                status_text="Incomplete Response",
                is_incomplete=True,
                error_message="Response object was missing in the recorded HAR entry.",
            )

        status_code = int(res_raw.get("status", 0))
        status_text = str(res_raw.get("statusText", ""))
        headers = self._extract_headers(res_raw.get("headers"))
        cookies = self._extract_cookies(res_raw.get("cookies"))
        redirect_url = str(res_raw.get("redirectURL", "")).strip() or None

        # Parse Response Body
        content = res_raw.get("content") or {}
        content_mime = content.get("mimeType", "").lower().split(";")[0].strip()
        content_text = content.get("text")
        encoding = content.get("encoding")
        body_size = int(content.get("size", len(content_text.encode("utf-8")) if content_text else 0))

        json_payload: Optional[Any] = None
        is_binary = False

        if encoding == "base64":
            is_binary = True
        elif "json" in content_mime or (content_text and content_text.strip().startswith(("{", "["))):
            if content_text:
                try:
                    json_payload = json.loads(content_text)
                except json.JSONDecodeError:
                    pass

        body = ResponseBody(
            mime_type=content_mime or None,
            raw_text=content_text if not is_binary else None,
            json_payload=json_payload,
            is_binary=is_binary,
            size_bytes=body_size,
            encoding=encoding,
        )

        is_incomplete = status_code == 0 or (content.get("text") is None and body_size > 0 and not is_binary)
        if is_incomplete:
            result.warnings.append(f"Entry #{index} has incomplete response (status: {status_code}).")

        return NormalizedResponse(
            status_code=status_code,
            status_text=status_text,
            headers=headers,
            cookies=cookies,
            body=body,
            mime_type=content_mime or self._extract_mime_from_headers(headers),
            body_size=body_size,
            time_ms=duration_ms,
            redirect_url=redirect_url,
            is_incomplete=is_incomplete,
        )

    def _extract_mime_from_headers(self, headers: List[HeaderItem]) -> Optional[str]:
        """Extract primary MIME type from Content-Type header."""
        for h in headers:
            if h.name.lower() == "content-type":
                return h.value.lower().split(";")[0].strip()
        return None

    def _build_normalized_url(
        self, scheme: str, host: str, port: Optional[int], path: str, query_params: List[QueryParamItem]
    ) -> str:
        """Construct deterministic normalized URL."""
        port_str = f":{port}" if port and port not in (80, 443) else ""
        base = f"{scheme}://{host}{port_str}{path}"
        if query_params:
            from urllib.parse import urlencode
            query_str = urlencode([(q.name, q.value) for q in query_params])
            return f"{base}?{query_str}"
        return base

    def _classify_is_api_call(
        self, request: NormalizedRequest, response: Optional[NormalizedResponse]
    ) -> bool:
        """Determine if interaction is an API call or a static resource."""
        # 1. Check file extension
        for ext in self.STATIC_EXTENSIONS:
            if request.path.lower().endswith(ext):
                return False

        # 2. Check JSON mime types
        if request.mime_type and "json" in request.mime_type:
            return True
        if response and response.mime_type and "json" in response.mime_type:
            return True

        # 3. Check route path hints
        path_lower = request.path.lower()
        if "/api/" in path_lower or "/v1/" in path_lower or "/graphql" in path_lower:
            return True

        # 4. Check XHR headers
        requested_with = request.get_header("x-requested-with")
        if requested_with and "xmlhttprequest" in requested_with.lower():
            return True

        return True
