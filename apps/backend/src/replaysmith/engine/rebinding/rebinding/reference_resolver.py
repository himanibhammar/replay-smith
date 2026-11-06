"""Runtime value reference resolver for instantiating templated requests."""

import copy
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, urlunparse

from replaysmith.engine.ingestion.models.request import NormalizedRequest
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.rebinding.models.template import TemplatedRequest
from replaysmith.engine.rebinding.rebinding.placeholder_manager import (
    PLACEHOLDER_REGEX,
    ParsedPlaceholder,
    PlaceholderManager,
)
from replaysmith.engine.rebinding.rebinding.template_engine import (
    set_value_at_json_pointer,
    unescape_json_pointer_token,
)


class UnresolvedReferenceError(RuntimeError):
    """Raised when a placeholder cannot be resolved from the runtime execution context."""

    def __init__(self, placeholder: str, message: str):
        super().__init__(f"Failed to resolve placeholder '{placeholder}': {message}")
        self.placeholder = placeholder


def get_value_at_json_pointer(target: Any, pointer: str) -> Any:
    """Retrieve scalar or sub-object from target at RFC 6901 pointer."""
    clean = pointer[1:] if pointer.startswith("#") else pointer
    if not clean or clean == "/":
        return target

    tokens = [unescape_json_pointer_token(t) for t in clean.strip("/").split("/")]
    curr = target

    for token in tokens:
        if isinstance(curr, dict):
            if token in curr:
                curr = curr[token]
            else:
                raise KeyError(f"Key '{token}' not found in dict")
        elif isinstance(curr, list):
            try:
                idx = int(token)
                curr = curr[idx]
            except (ValueError, IndexError):
                raise IndexError(f"Index '{token}' invalid or out of bounds in list")
        else:
            raise ValueError(f"Cannot traverse into primitive of type {type(curr)}")

    return curr


class ReferenceResolver:
    """Resolves template placeholders against runtime interaction responses and secrets."""

    @classmethod
    def resolve_placeholder_value(
        cls,
        parsed: ParsedPlaceholder,
        runtime_context: Dict[str, Any],
    ) -> Any:
        """Resolve a single parsed placeholder into its runtime concrete value."""
        # 1. Direct placeholder mapping override in runtime context
        if parsed.raw_expression in runtime_context:
            return runtime_context[parsed.raw_expression]

        # 2. Secret resolution
        if parsed.is_secret:
            secrets = (
                runtime_context.get("secrets")
                or runtime_context.get("credentials")
                or runtime_context
            )
            key = parsed.secret_key
            if key in secrets:
                return secrets[key]
            # Try lowercase / normalized variants
            for k, v in secrets.items():
                if k.lower().replace("-", "_") == (key or "").lower().replace("-", "_"):
                    return v

            # Fallback: check dynamic extracted variables in runtime_context (e.g. access_token produced in earlier response)
            clean_key = (key or "").lower().replace("-", "_")
            for k, v in runtime_context.items():
                if k in ("responses", "secrets", "credentials"):
                    continue
                if isinstance(v, str) and clean_key in k.lower().replace("-", "_"):
                    return v

            raise UnresolvedReferenceError(
                parsed.raw_expression, f"Secret '{key}' not found in runtime context"
            )

        # 3. Dynamic value resolution from producer response
        pid = parsed.producer_id
        if not pid:
            raise UnresolvedReferenceError(parsed.raw_expression, "Missing producer interaction ID")

        # Context might store responses by interaction_id directly or under "responses"
        producer_resp = runtime_context.get(pid)
        if producer_resp is None and "responses" in runtime_context:
            producer_resp = runtime_context["responses"].get(pid)

        if producer_resp is None:
            raise UnresolvedReferenceError(
                parsed.raw_expression,
                f"Producer interaction response '{pid}' not found in runtime context",
            )

        # Handle producer_resp as NormalizedResponse model or as plain dictionary
        component = parsed.target_component
        path = parsed.target_path or ""

        if component == "body":
            # Extract JSON payload or raw text
            body_obj: Any = None
            if hasattr(producer_resp, "body") and producer_resp.body:
                body_obj = producer_resp.body.json_payload or producer_resp.body.raw_text
            elif isinstance(producer_resp, dict):
                body_dict = producer_resp.get("body", {})
                if isinstance(body_dict, dict):
                    body_obj = body_dict.get("json_payload") or body_dict.get("raw_text")
                else:
                    body_obj = body_dict

            if body_obj is None:
                raise UnresolvedReferenceError(
                    parsed.raw_expression, f"No response body found for producer '{pid}'"
                )

            if path:
                try:
                    return get_value_at_json_pointer(body_obj, path)
                except Exception as ex:
                    raise UnresolvedReferenceError(
                        parsed.raw_expression, f"Failed accessing JSON pointer '{path}': {ex}"
                    )
            return body_obj

        elif component == "header":
            header_name = path
            headers: List[Any] = []
            if hasattr(producer_resp, "headers"):
                headers = producer_resp.headers
            elif isinstance(producer_resp, dict):
                headers = producer_resp.get("headers", [])

            for h in headers:
                h_name = getattr(h, "name", None) or (h.get("name") if isinstance(h, dict) else "")
                h_val = getattr(h, "value", None) or (h.get("value") if isinstance(h, dict) else "")
                if h_name.lower() == header_name.lower():
                    return h_val

            raise UnresolvedReferenceError(
                parsed.raw_expression, f"Header '{header_name}' not found in producer response"
            )

        elif component == "cookie":
            cookie_name = path
            cookies: List[Any] = []
            if hasattr(producer_resp, "cookies"):
                cookies = producer_resp.cookies
            elif isinstance(producer_resp, dict):
                cookies = producer_resp.get("cookies", [])

            for c in cookies:
                c_name = getattr(c, "name", None) or (c.get("name") if isinstance(c, dict) else "")
                c_val = getattr(c, "value", None) or (c.get("value") if isinstance(c, dict) else "")
                if c_name.lower() == cookie_name.lower():
                    return c_val

            raise UnresolvedReferenceError(
                parsed.raw_expression, f"Cookie '{cookie_name}' not found in producer response"
            )

        elif component == "path":
            try:
                seg_idx = int(path)
            except ValueError:
                seg_idx = 0

            url_str = ""
            if hasattr(producer_resp, "redirect_url") and producer_resp.redirect_url:
                url_str = producer_resp.redirect_url
            elif isinstance(producer_resp, dict) and producer_resp.get("redirect_url"):
                url_str = producer_resp["redirect_url"]

            if not url_str:
                raise UnresolvedReferenceError(
                    parsed.raw_expression, f"No redirect URL present in producer '{pid}'"
                )

            p = urlparse(url_str)
            segments = [s for s in p.path.strip("/").split("/") if s]
            if 0 <= seg_idx < len(segments):
                return segments[seg_idx]

            raise UnresolvedReferenceError(
                parsed.raw_expression, f"Path segment {seg_idx} out of range in '{url_str}'"
            )

        raise UnresolvedReferenceError(
            parsed.raw_expression, f"Unsupported target component '{component}'"
        )

    @classmethod
    def resolve_string(cls, template_str: str, runtime_context: Dict[str, Any]) -> str:
        """Replace all placeholder occurrences within an arbitrary string."""
        if not template_str:
            return template_str

        def _sub_match(match: re.Match) -> str:
            full_match = match.group(0)
            parsed = PlaceholderManager.parse_placeholder(full_match)
            if not parsed:
                return full_match
            val = cls.resolve_placeholder_value(parsed, runtime_context)
            return str(val)

        return PLACEHOLDER_REGEX.sub(_sub_match, template_str)

    @classmethod
    def resolve_json_value(cls, json_obj: Any, runtime_context: Dict[str, Any]) -> Any:
        """Recursively resolve placeholders inside an arbitrary JSON structure."""
        if isinstance(json_obj, dict):
            return {k: cls.resolve_json_value(v, runtime_context) for k, v in json_obj.items()}
        elif isinstance(json_obj, list):
            return [cls.resolve_json_value(item, runtime_context) for item in json_obj]
        elif isinstance(json_obj, str):
            # Check for exact single placeholder vs embedded placeholder
            parsed = PlaceholderManager.parse_placeholder(json_obj)
            if parsed and parsed.raw_expression == json_obj:
                return cls.resolve_placeholder_value(parsed, runtime_context)
            return cls.resolve_string(json_obj, runtime_context)
        return json_obj

    @classmethod
    def resolve_request(
        cls,
        templated_req: TemplatedRequest,
        runtime_context: Dict[str, Any],
    ) -> NormalizedRequest:
        """Instantiate a concrete NormalizedRequest from a TemplatedRequest and runtime context."""
        # Resolve path and query string
        resolved_path = cls.resolve_string(templated_req.path, runtime_context)

        resolved_query_params = []
        for q in templated_req.query_params:
            copy_q = copy.deepcopy(q)
            copy_q.value = cls.resolve_string(copy_q.value, runtime_context)
            resolved_query_params.append(copy_q)

        # Resolve headers
        resolved_headers = []
        for h in templated_req.headers:
            copy_h = copy.deepcopy(h)
            copy_h.value = cls.resolve_string(copy_h.value, runtime_context)
            resolved_headers.append(copy_h)

        # Resolve cookies
        resolved_cookies = []
        for c in templated_req.cookies:
            copy_c = copy.deepcopy(c)
            copy_c.value = cls.resolve_string(copy_c.value, runtime_context)
            resolved_cookies.append(copy_c)

        # Resolve body
        resolved_body = None
        if templated_req.body:
            resolved_body = copy.deepcopy(templated_req.body)
            if resolved_body.json_payload is not None:
                resolved_body.json_payload = cls.resolve_json_value(
                    resolved_body.json_payload, runtime_context
                )
            elif resolved_body.form_data:
                for f_key, f_val in resolved_body.form_data.items():
                    resolved_body.form_data[f_key] = cls.resolve_json_value(f_val, runtime_context)
            elif resolved_body.raw_text:
                resolved_body.raw_text = cls.resolve_string(
                    resolved_body.raw_text, runtime_context
                )

        # Reconstruct normalized URL
        parsed = urlparse(templated_req.original_url)
        query_str = (
            "&".join(f"{q.name}={q.value}" for q in resolved_query_params)
            if resolved_query_params
            else ""
        )
        resolved_url = urlunparse((
            templated_req.url_scheme or parsed.scheme or "http",
            templated_req.host + (f":{templated_req.port}" if templated_req.port else ""),
            resolved_path,
            parsed.params,
            query_str,
            parsed.fragment,
        ))

        return NormalizedRequest(
            request_id=templated_req.request_id,
            sequence_index=templated_req.sequence_index,
            method=templated_req.method,
            original_url=templated_req.original_url,
            normalized_url=resolved_url,
            url_scheme=templated_req.url_scheme,
            host=templated_req.host,
            port=templated_req.port,
            path=resolved_path,
            query_params=resolved_query_params,
            headers=resolved_headers,
            cookies=resolved_cookies,
            body=resolved_body,
            timestamp=templated_req.timestamp,
        )
