"""Local Ollama Qwen provider client supporting repository repair."""

import asyncio
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional, Type
import httpx

from replaysmith.engine.repair.provider.models import (
    HealthCheckResult,
    HealthStatus,
    LLMMessage,
    LLMResponse,
    LLMRole,
    ProviderConfig,
    ProviderType,
    TokenUsage,
    ToolCall,
)

logger = logging.getLogger("replaysmith.repair.provider.ollama")


class OllamaClient:
    """Local inference provider client for models served via Ollama (e.g. DeepSeek Coder, Qwen)."""

    def __init__(self, config: Optional[ProviderConfig] = None) -> None:
        self.config = config or ProviderConfig(provider_name="ollama")
        self.enabled = (
            os.environ.get("REPAIR_OLLAMA_ENABLED")
            or os.environ.get("REPAIR_DEEPSEEK_ENABLED")
            or os.environ.get("REPAIR_QWEN_ENABLED", "true")
        ).lower() in ("true", "1", "yes")
        self.base_url = (
            os.environ.get("REPAIR_OLLAMA_BASE_URL")
            or os.environ.get("REPAIR_DEEPSEEK_BASE_URL")
            or os.environ.get("REPAIR_QWEN_BASE_URL")
            or self.config.base_url
            or "http://localhost:11434"
        ).rstrip("/")

        default_model = "deepseek-coder:6.7b-instruct"
        if getattr(self.config, "provider_name", None) == "qwen":
            default_model = os.environ.get("REPAIR_QWEN_MODEL", "qwen2.5-coder:7b-instruct")

        self.model_name = (
            self.config.model_name
            or os.environ.get("REPAIR_OLLAMA_MODEL")
            or os.environ.get("REPAIR_DEEPSEEK_MODEL")
            or (os.environ.get("REPAIR_QWEN_MODEL") if getattr(self.config, "provider_name", None) == "qwen" else None)
            or default_model
        )
        temp_env = os.environ.get("REPAIR_OLLAMA_TEMPERATURE") or os.environ.get("REPAIR_QWEN_TEMPERATURE")
        self.temperature = float(temp_env) if temp_env is not None else self.config.temperature
        ctx_env = os.environ.get("REPAIR_OLLAMA_CONTEXT_LENGTH") or os.environ.get("REPAIR_QWEN_CONTEXT_LENGTH")
        self.context_length = int(ctx_env) if ctx_env else (self.config.context_length or 16384)
        self.timeout_seconds = self.config.timeout_seconds
        self.seed = self.config.seed
        # Deadline machinery (overridable in tests): wall and monotonic clocks, poll interval, transport.
        self._wall_clock = time.time
        self._mono_clock = time.monotonic
        self.deadline_poll_seconds = 0.25
        self._transport: Optional[httpx.AsyncBaseTransport] = None
        self.last_request_options: Dict[str, Any] = {}

        if "deepseek" in self.model_name.lower():
            self.provider_label = ProviderType.LIVE_DEEPSEEK.value
        elif "qwen" in self.model_name.lower():
            self.provider_label = ProviderType.LIVE_QWEN.value
        else:
            self.provider_label = ProviderType.LIVE_OLLAMA.value

    def is_configured(self) -> bool:
        """Return True if local execution via Ollama is enabled and base URL is set."""
        return bool(self.enabled and self.base_url and self.base_url.strip())

    async def health_check(self) -> HealthCheckResult:
        """Probe Ollama server connectivity, model installation, and GPU compatibility."""
        if not self.enabled:
            return HealthCheckResult(
                provider_type=self.provider_label,
                status=HealthStatus.UNCONFIGURED,
                model_name=self.model_name,
                message=f"Local execution for {self.model_name} is disabled.",
                details={"enabled": False},
            )

        tags_url = f"{self.base_url}/api/tags"
        try:
            async with httpx.AsyncClient(timeout=4.0, transport=self._transport) as client:
                resp = await client.get(tags_url)

            if resp.status_code != 200:
                return HealthCheckResult(
                    provider_type=self.provider_label,
                    status=HealthStatus.ERROR,
                    model_name=self.model_name,
                    message=f"Ollama server returned HTTP {resp.status_code}.",
                    details={"status_code": resp.status_code},
                )

            data = resp.json()
            models_list = data.get("models", [])
            available_names = [m.get("name", "") for m in models_list]

            # Exact tag match (or ':latest' only if caller passed an untagged model name)
            expected_tags = {self.model_name}
            if ":" not in self.model_name:
                expected_tags.add(f"{self.model_name}:latest")

            matched_entry = next(
                (m for m in models_list if m.get("name", "") in expected_tags),
                None,
            )
            model_found = matched_entry is not None

            if not model_found:
                return HealthCheckResult(
                    provider_type=self.provider_label,
                    status=HealthStatus.BLOCKED,
                    model_name=self.model_name,
                    message=(
                        f"Ollama server is active at {self.base_url}, but configured model "
                        f"'{self.model_name}' is not installed. Found models: {available_names}. "
                        "Automatic downloading is prohibited per research safety policy."
                    ),
                    details={
                        "available_models": available_names,
                        "server_reachable": True,
                        "model_present": False,
                    },
                )

            details_obj = matched_entry.get("details", {}) or {}
            return HealthCheckResult(
                provider_type=self.provider_label,
                status=HealthStatus.READY,
                model_name=matched_entry.get("name", self.model_name),
                message=f"Ollama server ready with model '{matched_entry.get('name', self.model_name)}'.",
                details={
                    "available_models": available_names,
                    "server_reachable": True,
                    "model_present": True,
                    "context_length": self.context_length,
                    "digest": matched_entry.get("digest"),
                    "size_bytes": matched_entry.get("size"),
                    "parameter_size": details_obj.get("parameter_size"),
                    "quantization_level": details_obj.get("quantization_level"),
                    "model_context_length": details_obj.get("context_length"),
                    "family": details_obj.get("family"),
                },
            )

        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            return HealthCheckResult(
                provider_type=self.provider_label,
                status=HealthStatus.SERVER_UNREACHABLE,
                model_name=self.model_name,
                message=f"Ollama server is unreachable at {self.base_url}: {exc}",
                details={"server_reachable": False, "error": str(exc)},
            )
        except Exception as exc:
            return HealthCheckResult(
                provider_type=self.provider_label,
                status=HealthStatus.ERROR,
                model_name=self.model_name,
                message=f"Ollama health check error: {exc}",
                details={"error": str(exc)},
            )

    def get_model_info(self) -> Dict[str, Any]:
        """Return metadata describing the local Ollama provider and active configuration."""
        p_name = "ollama_deepseek" if "deepseek" in self.model_name.lower() else ("ollama_qwen" if "qwen" in self.model_name.lower() else "ollama")
        return {
            "provider_label": self.provider_label,
            "provider_name": p_name,
            "base_url": self.base_url,
            "model_name": self.model_name,
            "context_length": self.context_length,
            "temperature": self.temperature,
            "hardware_target": "NVIDIA RTX 5060 Laptop GPU (8GB VRAM / 24GB RAM)",
            "is_configured": self.is_configured(),
        }


    async def get_server_version(self) -> Optional[str]:
        """Return the Ollama server version string (GET /api/version) or None if unavailable."""
        try:
            async with httpx.AsyncClient(timeout=4.0, transport=self._transport) as client:
                resp = await client.get(f"{self.base_url}/api/version")
            if resp.status_code == 200:
                return resp.json().get("version")
        except Exception:
            return None
        return None

    async def _stream_chat(self, endpoint: str, payload: Dict[str, Any], partial: Dict[str, Any]) -> Dict[str, Any]:
        """Stream /api/chat NDJSON, accumulating partial output into ``partial``; return an aggregated final dict."""
        from replaysmith.engine.repair.provider.client import ProviderError

        timeout = httpx.Timeout(connect=10.0, read=self.timeout_seconds, write=30.0, pool=10.0)
        final: Dict[str, Any] = {}
        async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
            async with client.stream("POST", endpoint, json=payload) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode("utf-8", errors="replace")
                    raise ProviderError(f"Ollama returned HTTP {resp.status_code}: {body[:300]}")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    if obj.get("error"):
                        raise ProviderError(f"Ollama stream error: {str(obj['error'])[:300]}")
                    if obj.get("model"):
                        partial["model"] = obj["model"]
                    msg = obj.get("message") or {}
                    if msg.get("content"):
                        partial["chunks"].append(msg["content"])
                    if msg.get("tool_calls"):
                        partial["tool_calls"].extend(msg["tool_calls"])
                    if obj.get("done"):
                        final = obj
        if not final:
            raise ProviderError("Ollama stream ended without a final 'done' message.")
        aggregated = dict(final)
        aggregated["model"] = final.get("model") or partial.get("model")
        aggregated["message"] = {
            "role": "assistant",
            "content": "".join(partial["chunks"]),
            "tool_calls": list(partial["tool_calls"]),
        }
        return aggregated

    async def _chat_with_deadline(self, endpoint: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Run the chat request under a TOTAL deadline (wall OR monotonic clock). Never retries.

        httpx timeouts are per-read inactivity limits and follow the monotonic clock, so they can
        neither bound total time nor notice system sleep. This enforces a hard total deadline.
        """
        from replaysmith.engine.repair.provider.client import InfrastructureError, InfrastructureTimeout

        partial: Dict[str, Any] = {"chunks": [], "tool_calls": [], "model": None}
        w0, m0 = self._wall_clock(), self._mono_clock()
        deadline = float(self.timeout_seconds)

        def _build(cls: Any, msg: str) -> Any:
            return cls(
                msg,
                partial_output="".join(partial["chunks"]),
                partial_tokens=len(partial["chunks"]),
                wall_elapsed_seconds=round(self._wall_clock() - w0, 3),
                monotonic_elapsed_seconds=round(self._mono_clock() - m0, 3),
                deadline_seconds=deadline,
                request_options=dict(self.last_request_options),
            )

        task = asyncio.ensure_future(self._stream_chat(endpoint, payload, partial))
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=self.deadline_poll_seconds)
                if done:
                    break
                if (self._wall_clock() - w0) >= deadline or (self._mono_clock() - m0) >= deadline:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    raise _build(
                        InfrastructureTimeout,
                        f"Ollama inference exceeded total deadline of {deadline}s (no retry attempted)",
                    )
            try:
                return task.result()
            except httpx.TimeoutException as texc:
                raise _build(InfrastructureTimeout, f"Ollama httpx timeout ({type(texc).__name__}) within {deadline}s deadline") from texc
            except (httpx.TransportError, json.JSONDecodeError) as exc:
                raise _build(InfrastructureError, f"Ollama transport interrupted: {type(exc).__name__}: {exc}") from exc
        except asyncio.CancelledError:
            task.cancel()
            raise

    async def generate(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        """Execute chat completion against Ollama /api/chat endpoint."""
        health = await self.health_check()
        if health.status != HealthStatus.READY:
            from replaysmith.engine.repair.provider.client import ProviderError
            raise ProviderError(f"Ollama provider ({self.model_name}) not ready: {health.message}")

        # Convert messages to Ollama format
        ollama_messages: List[Dict[str, Any]] = []
        for msg in messages:
            item: Dict[str, Any] = {"role": msg.role.value, "content": msg.content or ""}
            if msg.tool_calls:
                item["tool_calls"] = [
                    {
                        "function": {
                            "name": tc.tool_name,
                            "arguments": tc.arguments,
                        }
                    }
                    for tc in msg.tool_calls
                ]
            ollama_messages.append(item)

        options: Dict[str, Any] = {
            "temperature": temperature if temperature is not None else self.temperature,
            "num_ctx": self.context_length,
            "num_predict": max_tokens or self.config.max_output_tokens or 1024,
            "repeat_penalty": 1.15,
        }
        if self.seed is not None:
            options["seed"] = int(self.seed)
        self.last_request_options = dict(options)

        payload: Dict[str, Any] = {
            "model": self.model_name,
            "messages": ollama_messages,
            "stream": True,
            "options": options,
        }

        if tools:
            payload["tools"] = tools
        if response_format and response_format.get("type") == "json_object":
            payload["format"] = "json"

        endpoint = f"{self.base_url}/api/chat"
        start_time = time.perf_counter()
        data = await self._chat_with_deadline(endpoint, payload)
        latency = round(time.perf_counter() - start_time, 3)

        returned_model = data.get("model")
        expected_resp_models = {self.model_name}
        if ":" not in self.model_name:
            expected_resp_models.add(f"{self.model_name}:latest")
        if returned_model and returned_model not in expected_resp_models:
            from replaysmith.engine.repair.provider.client import ProviderError
            raise ProviderError(
                f"Ollama model mismatch: requested '{self.model_name}' but server responded with '{returned_model}'."
            )

        msg_data = data.get("message", {})
        content = msg_data.get("content")
        raw_tool_calls = msg_data.get("tool_calls", [])

        tool_calls: List[ToolCall] = []
        for idx, tc in enumerate(raw_tool_calls):
            fn = tc.get("function", {})
            args = fn.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {"raw_args": args}
            tool_calls.append(
                ToolCall(
                    call_id=f"qwen_call_{idx}",
                    tool_name=fn.get("name", "unknown"),
                    arguments=args if isinstance(args, dict) else {},
                )
            )

        prompt_tokens = data.get("prompt_eval_count", 0) or 0
        completion_tokens = data.get("eval_count", 0) or 0
        usage = TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )

        return LLMResponse(
            provider_label=self.provider_label,
            content=content,
            tool_calls=tool_calls,
            finish_reason="stop" if data.get("done") else None,
            usage=usage,
            model=data.get("model", self.model_name),
            latency_seconds=latency,
        )

    async def generate_structured(
        self,
        messages: List[LLMMessage],
        schema: Optional[Type[Any]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        """Request structured JSON response from local Ollama model."""
        resp = await self.generate(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens or 2048,
            response_format={"type": "json_object"},
        )
        parsed_data = None
        if resp.content:
            raw = resp.content.strip()
            if "```json" in raw:
                raw = raw.split("```json", 1)[1].split("```", 1)[0].strip()
            elif "```" in raw:
                for block in raw.split("```"):
                    cand = block.strip()
                    if cand.startswith("{") and cand.endswith("}"):
                        raw = cand
                        break
            try:
                loaded = json.loads(raw)
                parsed_data = loaded if isinstance(loaded, dict) else {"raw_json": resp.content}
            except Exception:
                parsed_data = {"raw_json": resp.content}
        resp.structured_data = parsed_data
        return resp

    async def request_tool_calls(
        self,
        messages: List[LLMMessage],
        tools: List[Dict[str, Any]],
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """Issue tool calling request to Qwen."""
        return await self.generate(messages=messages, tools=tools, temperature=temperature)

    async def submit_tool_results(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """Submit tool response results back to Qwen."""
        return await self.generate(messages=messages, tools=tools, temperature=temperature)


class OllamaQwenClient(OllamaClient):
    """Backwards-compatibility client targeting Qwen models specifically (Prompt 13)."""

    def __init__(self, config: Optional[ProviderConfig] = None) -> None:
        cfg = config or ProviderConfig(
            provider_name="qwen",
            model_name=os.environ.get("REPAIR_QWEN_MODEL", "qwen2.5-coder:7b-instruct"),
            base_url=os.environ.get("REPAIR_QWEN_BASE_URL", "http://localhost:11434"),
        )
        if not cfg.model_name:
            cfg.model_name = os.environ.get("REPAIR_QWEN_MODEL", "qwen2.5-coder:7b-instruct")
        super().__init__(cfg)


