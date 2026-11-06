"""HTTP header sanitization, hop-by-hop exclusion, and security policy."""

from typing import Dict, List, Optional
from replaysmith.engine.ingestion.models.request import HeaderItem

# Hop-by-hop and transport headers that should not be replayed across connections
HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",  # Handled automatically by HTTP client based on actual payload
}

# Browser pseudo-headers and client-specific metadata
PSEUDO_AND_BROWSER_HEADERS = {
    ":method",
    ":path",
    ":authority",
    ":scheme",
    ":status",
    "sec-ch-ua",
    "sec-ch-ua-mobile",
    "sec-ch-ua-platform",
    "sec-fetch-dest",
    "sec-fetch-mode",
    "sec-fetch-site",
    "sec-fetch-user",
}

# Headers that contain sensitive credential material
SENSITIVE_HEADERS = {
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "api-key",
    "x-auth-token",
}


class HeaderPolicy:
    """Filters, sanitizes, and prepares headers for safe server-side replay."""

    @classmethod
    def filter_request_headers(
        cls,
        headers: List[HeaderItem],
        custom_headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        """
        Filter out transport and browser hop-by-hop headers, preserving application headers.
        """
        result: Dict[str, str] = {}
        for h in headers:
            name_clean = h.name.strip()
            name_lower = name_clean.lower()

            if name_lower in HOP_BY_HOP_HEADERS or name_lower in PSEUDO_AND_BROWSER_HEADERS:
                continue

            result[name_clean] = h.value

        if custom_headers:
            result.update(custom_headers)

        return result

    @classmethod
    def sanitize_headers_for_report(cls, headers: Dict[str, str]) -> Dict[str, str]:
        """
        Produce a sanitized copy of headers safe for logging and persistent reports.
        """
        sanitized: Dict[str, str] = {}
        for k, v in headers.items():
            if k.lower() in SENSITIVE_HEADERS:
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = v
        return sanitized
