"""Cryptographic sensitive data redactor and consistent pseudonymization engine."""

import copy
import hmac
import hashlib
import json
import logging
import secrets
from typing import Any, Dict, List, Optional, Set, Tuple, Union
from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.metadata import (
    RedactionCategory,
    RedactionRecord,
    RedactionSummary,
)
from replaysmith.engine.ingestion.models.request import CookieItem, HeaderItem, QueryParamItem
from replaysmith.engine.ingestion.security.sensitive_fields import (
    DEFAULT_SENSITIVE_BODY_KEYS,
    DEFAULT_SENSITIVE_HEADERS,
    DEFAULT_SENSITIVE_QUERY_PARAMS,
)

logger = logging.getLogger("replaysmith.ingestion.security")


class SensitiveDataRedactor:
    """Detects and replaces sensitive credentials with deterministic, irreversible cryptographic pseudonyms."""

    def __init__(
        self,
        sensitive_headers: Optional[Set[str]] = None,
        sensitive_query_params: Optional[Set[str]] = None,
        sensitive_body_keys: Optional[Set[str]] = None,
        workflow_salt: Optional[bytes] = None,
        salt: Optional[bytes] = None,
    ) -> None:
        self.sensitive_headers = sensitive_headers or set(DEFAULT_SENSITIVE_HEADERS)
        self.sensitive_query_params = sensitive_query_params or set(DEFAULT_SENSITIVE_QUERY_PARAMS)
        self.sensitive_body_keys = sensitive_body_keys or set(DEFAULT_SENSITIVE_BODY_KEYS)
        # Cryptographic salt unique to this redaction session; never persisted
        self.salt = salt or workflow_salt or secrets.token_bytes(32)

    def pseudonymize(self, raw_value: str, category: Union[RedactionCategory, str]) -> str:
        """Derive a deterministic, non-reversible pseudonym token for a sensitive value."""
        if not raw_value:
            return ""

        digest = hmac.new(self.salt, raw_value.encode("utf-8"), hashlib.sha256).hexdigest()
        short_hash = digest[:12]
        cat_str = category.value if hasattr(category, "value") else str(category).upper()
        return f"PSEUDO_{cat_str}_{short_hash}"

    def redact_interactions(
        self, interactions: List[NormalizedInteraction]
    ) -> Tuple[List[NormalizedInteraction], RedactionSummary]:
        """Deeply inspect and redact sensitive elements across all interactions in a workflow."""
        redacted_interactions: List[NormalizedInteraction] = []
        summary = RedactionSummary(complete=True)

        for interaction in interactions:
            interaction_copy = copy.deepcopy(interaction)
            prefix = f"interaction[{interaction_copy.sequence_index}]"

            # 1. Redact Request
            self._redact_request(interaction_copy.request, prefix, summary)

            # 2. Redact Response
            if interaction_copy.response:
                self._redact_response(interaction_copy.response, prefix, summary)

            redacted_interactions.append(interaction_copy)

        # Compute summary totals
        summary.total_redactions = len(summary.records)
        unique_categories = list({r.category for r in summary.records})
        summary.categories_found = sorted(unique_categories, key=lambda c: c.value)

        return redacted_interactions, summary

    def _redact_request(
        self, req: Any, prefix: str, summary: RedactionSummary
    ) -> None:
        """Sanitize request headers, cookies, query parameters, and payload body."""
        req_prefix = f"{prefix}.request"

        # Headers
        req.headers = self._redact_header_list(req.headers, f"{req_prefix}.headers", summary)

        # Cookies
        req.cookies = self._redact_cookie_list(req.cookies, f"{req_prefix}.cookies", summary)

        # Query Parameters
        req.query_params = self._redact_query_param_list(
            req.query_params, f"{req_prefix}.query", summary
        )

        # Body
        if req.body:
            self._redact_body(req.body, f"{req_prefix}.body", summary)

    def _redact_response(
        self, res: Any, prefix: str, summary: RedactionSummary
    ) -> None:
        """Sanitize response headers, set-cookie, and response payload."""
        res_prefix = f"{prefix}.response"

        # Headers
        res.headers = self._redact_header_list(res.headers, f"{res_prefix}.headers", summary)

        # Cookies
        res.cookies = self._redact_cookie_list(res.cookies, f"{res_prefix}.cookies", summary)

        # Body (e.g. auth responses returning tokens)
        if res.body:
            self._redact_body(res.body, f"{res_prefix}.body", summary)

    def _redact_header_list(
        self, headers: List[HeaderItem], path_prefix: str, summary: RedactionSummary
    ) -> List[HeaderItem]:
        """Redact sensitive header values."""
        new_headers: List[HeaderItem] = []
        for h in headers:
            lower_name = h.name.lower().strip()
            if lower_name in self.sensitive_headers:
                category = RedactionCategory.AUTHORIZATION_HEADER
                if "cookie" in lower_name:
                    category = RedactionCategory.SESSION_COOKIE
                elif "api" in lower_name or "key" in lower_name:
                    category = RedactionCategory.API_KEY

                val = h.value.strip()
                pseudo = ""
                if val.lower().startswith("bearer "):
                    raw_token = val[7:].strip()
                    pseudo = f"Bearer {self.pseudonymize(raw_token, category)}"
                else:
                    pseudo = self.pseudonymize(val, category)

                record = RedactionRecord(
                    field_path=f"{path_prefix}.{h.name}",
                    category=category,
                    is_pseudonymized=True,
                    pseudo_value=pseudo,
                )
                summary.records.append(record)
                new_headers.append(HeaderItem(name=h.name, value=pseudo))
            else:
                new_headers.append(h)
        return new_headers

    def _redact_cookie_list(
        self, cookies: List[CookieItem], path_prefix: str, summary: RedactionSummary
    ) -> List[CookieItem]:
        """Redact cookie values."""
        new_cookies: List[CookieItem] = []
        for c in cookies:
            pseudo = self.pseudonymize(c.value, RedactionCategory.SESSION_COOKIE)
            record = RedactionRecord(
                field_path=f"{path_prefix}.{c.name}",
                category=RedactionCategory.SESSION_COOKIE,
                is_pseudonymized=True,
                pseudo_value=pseudo,
            )
            summary.records.append(record)
            c_copy = c.model_copy(update={"value": pseudo})
            new_cookies.append(c_copy)
        return new_cookies

    def _redact_query_param_list(
        self, params: List[QueryParamItem], path_prefix: str, summary: RedactionSummary
    ) -> List[QueryParamItem]:
        """Redact sensitive query parameters."""
        new_params: List[QueryParamItem] = []
        for q in params:
            if q.name.lower() in self.sensitive_query_params:
                pseudo = self.pseudonymize(q.value, RedactionCategory.QUERY_PARAM)
                record = RedactionRecord(
                    field_path=f"{path_prefix}.{q.name}",
                    category=RedactionCategory.QUERY_PARAM,
                    is_pseudonymized=True,
                    pseudo_value=pseudo,
                )
                summary.records.append(record)
                new_params.append(QueryParamItem(name=q.name, value=pseudo))
            else:
                new_params.append(q)
        return new_params

    def _redact_body(
        self, body: Any, path_prefix: str, summary: RedactionSummary
    ) -> None:
        """Deeply inspect and redact JSON, form, or mark binary body."""
        if body.is_binary:
            summary.complete = False
            summary.notes = (summary.notes or "") + " Binary payload encountered; deep key inspection unsupported."
            return

        # 1. JSON Payload Redaction
        if body.json_payload is not None:
            redacted_json = self._redact_json_element(
                body.json_payload, path_prefix, summary
            )
            body.json_payload = redacted_json
            try:
                body.raw_text = json.dumps(redacted_json, indent=2)
            except Exception:
                pass

        # 2. Form Data Redaction
        form_data = getattr(body, "form_data", None)
        if form_data is not None:
            new_form: Dict[str, Any] = {}
            for k, v in form_data.items():
                if k.lower() in self.sensitive_body_keys:
                    cat = self._infer_body_category(k)
                    str_val = str(v)
                    pseudo = self.pseudonymize(str_val, cat)
                    record = RedactionRecord(
                        field_path=f"{path_prefix}.form.{k}",
                        category=cat,
                        is_pseudonymized=True,
                        pseudo_value=pseudo,
                    )
                    summary.records.append(record)
                    new_form[k] = pseudo
                else:
                    new_form[k] = v
            body.form_data = new_form

    def _redact_json_element(
        self, element: Any, current_path: str, summary: RedactionSummary
    ) -> Any:
        """Recursively traverse and redact JSON objects and lists."""
        if isinstance(element, dict):
            new_dict: Dict[str, Any] = {}
            for k, v in element.items():
                field_path = f"{current_path}.{k}"
                if k.lower() in self.sensitive_body_keys:
                    category = self._infer_body_category(k)
                    pseudo = self.pseudonymize(str(v), category)
                    record = RedactionRecord(
                        field_path=field_path,
                        category=category,
                        is_pseudonymized=True,
                        pseudo_value=pseudo,
                    )
                    summary.records.append(record)
                    new_dict[k] = pseudo
                else:
                    new_dict[k] = self._redact_json_element(v, field_path, summary)
            return new_dict
        elif isinstance(element, list):
            return [
                self._redact_json_element(item, f"{current_path}[{idx}]", summary)
                for idx, item in enumerate(element)
            ]
        return element

    def _infer_body_category(self, key_name: str) -> RedactionCategory:
        """Categorize sensitive field based on key semantics."""
        k = key_name.lower()
        if "pass" in k or "pwd" in k:
            return RedactionCategory.PASSWORD
        if "card" in k or "cvv" in k or "cvc" in k or "pan" in k:
            return RedactionCategory.CREDIT_CARD
        if "token" in k or "secret" in k:
            return RedactionCategory.TOKEN_SECRET
        if "key" in k:
            return RedactionCategory.API_KEY
        if "ssn" in k or "social" in k:
            return RedactionCategory.PERSONAL_DATA
        return RedactionCategory.OTHER
