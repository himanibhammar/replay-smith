"""Local budget-enforcing OpenAI-compatible proxy (127.0.0.1 only).

Agents (Aider, ...) talk ONLY to this proxy with a per-run random token. The provider key (if any) lives only in the
proxy process. Streaming is disabled (``stream`` is forced to false) so accounting is exact. No automatic retries.
"""

import asyncio
import hashlib
import json
import logging
import secrets
import time
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from replaysmith.engine.budget.manager import BudgetManager
from replaysmith.engine.budget.redaction import SecretScrubber, SecretScrubbingFilter
from replaysmith.engine.budget.tokens import estimate_tokens
from replaysmith.engine.budget.upstreams import (
    NotConfigured,
    Upstream,
    UpstreamHTTPError,
    UpstreamTransportError,
)

logger = logging.getLogger("replaysmith.budget.proxy")


class ProxyConfig(BaseModel):
    token: str = ""  # per-run local token; generated if empty
    max_tokens_ceiling: int = 4096
    max_body_bytes: int = 2 * 1024 * 1024
    max_requests: int = 50
    request_deadline_seconds: float = 120.0
    purpose: str = "smoke"
    plumbing_only: bool = False
    # Circuit breaker: clients such as Aider retry on 5xx/timeouts by themselves. After this many CONSECUTIVE upstream
    # failures the proxy refuses further requests without contacting the upstream (each timeout is otherwise charged).
    max_consecutive_failures: int = 2


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": code, "code": code}}, status_code=status)


def create_proxy_app(
    manager: BudgetManager,
    upstream: Upstream,
    config: Optional[ProxyConfig] = None,
    scrubber: Optional[SecretScrubber] = None,
) -> FastAPI:
    cfg = config or ProxyConfig()
    if not cfg.token:
        cfg.token = secrets.token_urlsafe(24)
    scr = scrubber or SecretScrubber()
    scr.register(cfg.token)
    if not any(isinstance(f, SecretScrubbingFilter) for f in logger.filters):
        logger.addFilter(SecretScrubbingFilter(scr))
    app = FastAPI(title="ReplaySmith budget proxy")
    app.state.config = cfg
    app.state.request_count = 0
    app.state.upstream_attempts = 0
    app.state.consecutive_failures = 0
    lock = asyncio.Lock()

    def _authed(request: Request) -> bool:
        got = request.headers.get("authorization", "")
        return got.startswith("Bearer ") and secrets.compare_digest(got[7:], cfg.token)

    @app.get("/v1/models")
    async def models(request: Request) -> JSONResponse:
        if not _authed(request):
            return _err(401, "invalid_proxy_token", "Missing or invalid proxy token.")
        ids = sorted(manager.config.prices.keys())
        return JSONResponse({"object": "list", "data": [{"id": i, "object": "model", "owned_by": "budget-proxy"} for i in ids]})

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> JSONResponse:
        if not _authed(request):
            return _err(401, "invalid_proxy_token", "Missing or invalid proxy token.")
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > cfg.max_body_bytes:
            return _err(413, "body_too_large", f"Request body exceeds {cfg.max_body_bytes} bytes.")
        raw = await request.body()
        if len(raw) > cfg.max_body_bytes:
            return _err(413, "body_too_large", f"Request body exceeds {cfg.max_body_bytes} bytes.")
        async with lock:
            if app.state.consecutive_failures >= cfg.max_consecutive_failures:
                return _err(503, "upstream_circuit_open",
                            f"{app.state.consecutive_failures} consecutive upstream failures; run halted to prevent client-side retry spend.")
            if app.state.request_count >= cfg.max_requests:
                return _err(429, "max_requests_per_run", f"Run request limit {cfg.max_requests} reached.")
            app.state.request_count += 1
        try:
            payload: Dict[str, Any] = json.loads(raw)
            model = str(payload["model"])
            messages = payload["messages"]
            assert isinstance(messages, list)
        except Exception:
            return _err(400, "invalid_request", "Body must be JSON with 'model' and 'messages'.")

        # Never trust the client: force non-streaming and clamp output tokens.
        payload["stream"] = False
        payload.pop("stream_options", None)
        requested = payload.pop("max_completion_tokens", None)
        requested = payload.get("max_tokens", requested)
        try:
            requested_i = int(requested) if requested is not None else cfg.max_tokens_ceiling
        except (TypeError, ValueError):
            requested_i = cfg.max_tokens_ceiling
        max_tokens = max(1, min(requested_i, cfg.max_tokens_ceiling))
        payload["max_tokens"] = max_tokens

        est_in = estimate_tokens(json.dumps({"m": messages, "t": payload.get("tools")}, ensure_ascii=False))
        prompt_hash = hashlib.sha256(json.dumps(messages, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        auth = manager.authorize(
            provider=upstream.provider_label, model=model, estimated_input_tokens=est_in,
            max_output_tokens=max_tokens, thinking_budget_tokens=getattr(upstream, "thinking_reserve_tokens", 0),
            purpose=cfg.purpose, prompt_sha256=prompt_hash,
        )
        if not auth.ok:
            logger.warning("refused request model=%s reason=%s", model, auth.reason)
            return _err(402, f"budget_{(auth.reason or 'denied').lower()}", auth.detail)

        rid = auth.request_id
        t0 = time.monotonic()
        app.state.upstream_attempts += 1
        try:
            data = await asyncio.wait_for(upstream.chat(payload, cfg.request_deadline_seconds), cfg.request_deadline_seconds)
        except asyncio.TimeoutError:
            app.state.consecutive_failures += 1
            manager.reconcile(rid, input_tokens=0, output_tokens=0, outcome="UPSTREAM_TIMEOUT", ambiguous_failure=True)
            return _err(504, "upstream_timeout", f"Upstream exceeded the {cfg.request_deadline_seconds}s deadline (no retry).")
        except UpstreamHTTPError as exc:
            app.state.consecutive_failures += 1
            manager.reconcile(rid, input_tokens=0, output_tokens=0, outcome=f"UPSTREAM_HTTP_{exc.status}")
            return JSONResponse(exc.body if isinstance(exc.body, dict) else {"error": {"message": "upstream error"}}, status_code=exc.status)
        except UpstreamTransportError as exc:
            app.state.consecutive_failures += 1
            manager.reconcile(rid, input_tokens=0, output_tokens=0, outcome="UPSTREAM_TRANSPORT_ERROR", ambiguous_failure=True)
            return _err(502, "upstream_unreachable", f"Upstream transport failure: {exc} (no retry).")
        except NotConfigured as exc:
            manager.release(rid, outcome="UPSTREAM_NOT_CONFIGURED")
            return _err(503, "upstream_not_configured", scr.scrub(str(exc)))

        app.state.consecutive_failures = 0
        usage = data.get("usage") or {}
        estimated = False
        if "prompt_tokens" in usage and "completion_tokens" in usage:
            in_t, out_t = int(usage["prompt_tokens"]), int(usage["completion_tokens"])
            think_t = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0)
        else:
            text = "".join((c.get("message") or {}).get("content") or "" for c in data.get("choices", []))
            in_t, out_t, think_t, estimated = est_in, estimate_tokens(text), 0, True
        manager.reconcile(rid, input_tokens=in_t, output_tokens=out_t, thinking_tokens=think_t, outcome="OK", usage_estimated=estimated)
        logger.info("ok model=%s in=%s out=%s est=%s %.2fs", model, in_t, out_t, estimated, time.monotonic() - t0)
        return JSONResponse(data, headers={"X-ReplaySmith-Usage-Estimated": str(estimated).lower()})

    return app
