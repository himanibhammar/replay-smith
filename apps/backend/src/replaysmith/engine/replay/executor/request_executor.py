"""Safe HTTP request executor with dynamic value rebinding, SSRF guard, and redirect validation."""

import copy
import logging
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse
import httpx

from replaysmith.engine.ingestion.models.request import NormalizedRequest
from replaysmith.engine.rebinding.models.template import TemplatedRequest
from replaysmith.engine.rebinding.rebinding.reference_resolver import (
    ReferenceResolver,
    UnresolvedReferenceError,
)
from replaysmith.engine.replay.executor.execution_context import ReplayExecutionContext
from replaysmith.engine.replay.executor.header_policy import HeaderPolicy
from replaysmith.engine.replay.executor.response_capture import ResponseCapture
from replaysmith.engine.replay.models.configuration import RedirectPolicy, ReplayConfiguration
from replaysmith.engine.replay.models.interaction_result import InteractionStatus, ReplayInteractionResult
from replaysmith.engine.replay.security.network_guard import NetworkGuard, SSRFViolationError
from replaysmith.engine.replay.security.redirect_policy import RedirectSecurityError, RedirectValidator

logger = logging.getLogger("replaysmith.replay.executor")


class RequestExecutor:
    """Executes single HTTP interactions against authorized targets with runtime rebinding."""

    def __init__(
        self,
        config: ReplayConfiguration,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.config = config
        self._client = http_client
        self.authorized_origin = config.authorized_target_origin.strip().rstrip("/")
        # Local sandboxes allow loopback and docker container aliases
        self.allow_local_sandbox = config.execution_mode.value in (
            "DOCKER",
            "LOCAL_PROCESS",
            "IN_PROCESS",
        )

    def _retarget_url(self, raw_url: str) -> str:
        """Rewrite base origin of raw URL to point to authorized target origin."""
        parsed_target = urlparse(self.authorized_origin)
        parsed_url = urlparse(raw_url)

        return urlunparse((
            parsed_target.scheme,
            parsed_target.netloc,
            parsed_url.path or "/",
            parsed_url.params,
            parsed_url.query,
            parsed_url.fragment,
        ))

    async def execute_interaction(
        self,
        request_spec: TemplatedRequest | NormalizedRequest,
        context: ReplayExecutionContext,
        expected_status: Optional[int] = None,
        interaction_id: Optional[str] = None,
    ) -> ReplayInteractionResult:
        """
        Resolve placeholders, validate destination, execute HTTP request, and capture response.
        """
        interaction_id = interaction_id or getattr(request_spec, "interaction_id", None) or request_spec.request_id
        sequence_index = request_spec.sequence_index
        method = request_spec.method.upper()

        # 1. Resolve dynamic placeholders against runtime context
        resolver_context = context.build_resolver_context()
        resolved_req: NormalizedRequest

        if isinstance(request_spec, TemplatedRequest):
            try:
                resolved_req = ReferenceResolver.resolve_request(request_spec, resolver_context)
            except UnresolvedReferenceError as exc:
                context.log_diagnostic(f"Step {sequence_index}: Blocked by unresolved placeholder: {exc}")
                return ReplayInteractionResult(
                    interaction_id=interaction_id,
                    sequence_index=sequence_index,
                    status=InteractionStatus.BLOCKED,
                    actual_method=method,
                    actual_url=request_spec.original_url,
                    error_classification="UNRESOLVED_REFERENCE",
                    error_detail=str(exc),
                    duration_ms=0.0,
                )
        else:
            resolved_req = request_spec

        # 2. Re-target URL to authorized destination origin and validate
        target_url = self._retarget_url(resolved_req.normalized_url or resolved_req.original_url)

        try:
            validated_url = NetworkGuard.validate_destination_url(
                url=target_url,
                authorized_origin=self.authorized_origin,
                allow_local_sandbox=self.allow_local_sandbox,
            )
        except SSRFViolationError as exc:
            context.log_diagnostic(f"Step {sequence_index}: Destination security violation: {exc}")
            return ReplayInteractionResult(
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                status=InteractionStatus.BLOCKED,
                actual_method=method,
                actual_url=target_url,
                error_classification="SECURITY_VIOLATION",
                error_detail=str(exc),
                duration_ms=0.0,
            )

        # 3. Filter and prepare headers and query parameters
        request_headers = HeaderPolicy.filter_request_headers(resolved_req.headers)

        # Preserve cookies from resolved request
        cookies_dict: Dict[str, str] = {c.name: c.value for c in resolved_req.cookies if c.value}

        # Multi-occurrence query parameters preservation
        query_tuples: List[Tuple[str, str]] = [
            (q.name, q.value) for q in resolved_req.query_params
        ]

        # Prepare request body
        json_body = None
        form_data = None
        content_bytes = None
        body_summary = None

        if resolved_req.body:
            if resolved_req.body.json_payload is not None:
                json_body = resolved_req.body.json_payload
                body_summary = {
                    "mime_type": "application/json",
                    "size_bytes": resolved_req.body.size_bytes,
                }
            elif resolved_req.body.form_data:
                form_data = resolved_req.body.form_data
                body_summary = {
                    "mime_type": "application/x-www-form-urlencoded",
                    "size_bytes": resolved_req.body.size_bytes,
                }
            elif resolved_req.body.raw_text:
                content_bytes = resolved_req.body.raw_text.encode("utf-8")
                body_summary = {
                    "mime_type": resolved_req.body.mime_type or "text/plain",
                    "size_bytes": len(content_bytes),
                }

        # 4. Dispatch HTTP Request
        client = self._client or httpx.AsyncClient(
            timeout=self.config.request_timeout_seconds,
            follow_redirects=False,
        )
        should_close_client = self._client is None

        start_time = time.perf_counter()
        raw_response: Optional[httpx.Response] = None
        current_req_url = validated_url
        hops = 0

        try:
            while True:
                resp = await client.request(
                    method=method,
                    url=current_req_url,
                    headers=request_headers,
                    cookies=cookies_dict,
                    params=query_tuples if hops == 0 else None,
                    json=json_body if hops == 0 else None,
                    data=form_data if hops == 0 else None,
                    content=content_bytes if hops == 0 else None,
                )

                # Check for redirect handling
                if resp.is_redirect and self.config.redirect_policy != RedirectPolicy.MANUAL:
                    hops += 1
                    if hops > self.config.max_redirects:
                        raise RedirectSecurityError(
                            resp.headers.get("location", ""),
                            f"Exceeded maximum allowed redirects ({self.config.max_redirects}).",
                        )

                    redirect_loc = resp.headers.get("location", "")
                    next_url = RedirectValidator.resolve_and_validate_redirect(
                        location=redirect_loc,
                        current_url=current_req_url,
                        authorized_origin=self.authorized_origin,
                        policy=self.config.redirect_policy,
                        allow_local_sandbox=self.allow_local_sandbox,
                    )
                    current_req_url = next_url
                    # Standard redirect semantics: change method to GET for 301/302/303
                    if resp.status_code in (301, 302, 303):
                        method = "GET"
                        json_body = None
                        form_data = None
                        content_bytes = None
                    continue

                raw_response = resp
                break

        except RedirectSecurityError as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            return ReplayInteractionResult(
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                status=InteractionStatus.FAILED,
                actual_method=method,
                actual_url=current_req_url,
                error_classification="REDIRECT_SECURITY_VIOLATION",
                error_detail=str(exc),
                duration_ms=duration_ms,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            return ReplayInteractionResult(
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                status=InteractionStatus.FAILED,
                actual_method=method,
                actual_url=current_req_url,
                error_classification="CONNECTION_FAILURE",
                error_detail=f"Failed to connect to target '{self.authorized_origin}': {exc}",
                duration_ms=duration_ms,
            )
        except httpx.TimeoutException as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            return ReplayInteractionResult(
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                status=InteractionStatus.FAILED,
                actual_method=method,
                actual_url=current_req_url,
                error_classification="REQUEST_TIMEOUT",
                error_detail=f"Execution timed out after {self.config.request_timeout_seconds}s: {exc}",
                duration_ms=duration_ms,
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            return ReplayInteractionResult(
                interaction_id=interaction_id,
                sequence_index=sequence_index,
                status=InteractionStatus.FAILED,
                actual_method=method,
                actual_url=current_req_url,
                error_classification="TRANSPORT_ERROR",
                error_detail=str(exc),
                duration_ms=duration_ms,
            )
        finally:
            if should_close_client:
                await client.aclose()

        elapsed_ms = (time.perf_counter() - start_time) * 1000

        # 5. Capture response, extract dynamic values, and record in context
        norm_resp, result, extracted_dict = ResponseCapture.capture(
            interaction_id=interaction_id,
            sequence_index=sequence_index,
            method=method,
            url=current_req_url,
            request_headers=request_headers,
            request_body_summary=body_summary,
            raw_response=raw_response,
            duration_ms=elapsed_ms,
            expected_status_code=expected_status,
            max_response_size_bytes=self.config.max_response_size_bytes,
        )

        context.record_response(
            interaction_id=interaction_id,
            sequence_index=sequence_index,
            response=norm_resp,
            extracted_values=extracted_dict,
        )

        return result
