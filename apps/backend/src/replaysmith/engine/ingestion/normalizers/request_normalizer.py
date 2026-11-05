"""Normalization logic for HTTP requests."""

from typing import List, Optional, Tuple
from urllib.parse import urlencode, urlparse, urlunparse
from replaysmith.engine.ingestion.models.request import (
    HeaderItem,
    NormalizedRequest,
    QueryParamItem,
)

STANDARD_HTTP_METHODS = {
    "GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE", "CONNECT"
}


class RequestNormalizer:
    """Normalizes recorded HTTP requests into canonical, reproducible structures."""

    @classmethod
    def normalize(
        cls, request: NormalizedRequest, warnings: Optional[List[str]] = None
    ) -> NormalizedRequest:
        """Standardize method, URL, headers, and query parameters in a request."""
        if warnings is None:
            warnings = []
        # 1. Standardize HTTP Method
        method = request.method.strip().upper()
        if method not in STANDARD_HTTP_METHODS:
            warnings.append(
                f"Request #{request.sequence_index} uses non-standard HTTP method: '{method}'."
            )

        # 2. Normalize URL and Components
        clean_url, scheme, host, port, path, query_params = cls._normalize_url(
            request.original_url, request.query_params, warnings, request.sequence_index
        )

        # 3. Normalize Headers (strip trailing whitespace, ensure casing preservation)
        normalized_headers = [
            HeaderItem(name=h.name.strip(), value=h.value.strip())
            for h in request.headers
        ]

        # 4. Return updated request
        return request.model_copy(
            update={
                "method": method,
                "normalized_url": clean_url,
                "url_scheme": scheme,
                "host": host,
                "port": port,
                "path": path,
                "query_params": query_params,
                "headers": normalized_headers,
            }
        )

    @classmethod
    def _normalize_url(
        cls,
        raw_url: str,
        existing_params: List[QueryParamItem],
        warnings: List[str],
        seq_idx: int,
    ) -> Tuple[str, str, str, int | None, str, List[QueryParamItem]]:
        """Parse, clean, and rebuild normalized URL without fragment."""
        try:
            parsed = urlparse(raw_url.strip())
        except Exception as exc:
            warnings.append(f"Request #{seq_idx} URL parsing encountered anomaly: {exc}")
            return raw_url, "http", "localhost", None, "/", existing_params

        scheme = (parsed.scheme or "http").lower()
        host = (parsed.hostname or "localhost").lower()
        port = parsed.port
        if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
            port = None

        path = parsed.path or "/"
        # Query parameters - sort canonically by key then value
        params = sorted(existing_params, key=lambda q: (q.name, q.value))

        # Construct normalized netloc
        netloc = host if not port else f"{host}:{port}"
        query_str = urlencode([(q.name, q.value) for q in params]) if params else ""

        # Reconstruct URL strictly without fragment
        clean_url = urlunparse((scheme, netloc, path, "", query_str, ""))
        return clean_url, scheme, host, port, path, params
