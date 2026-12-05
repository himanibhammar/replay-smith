"""Native Google Gemini API provider client using official google-genai SDK."""

import asyncio
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional, Type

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

logger = logging.getLogger("replaysmith.repair.provider.gemini")


def _redact_secrets(text: str) -> str:
    """Mask potential API keys or tokens in exception messages and logs."""
    if not text:
        return text
    import re
    text = re.sub(r"Bearer\s+[A-Za-z0-9_\-\.]+", "Bearer [REDACTED]", text, flags=re.IGNORECASE)
    text = re.sub(r"AQ\.[A-Za-z0-9_\-]{20,}", "AQ.[REDACTED]", text)
    text = re.sub(r"sk-[A-Za-z0-9_\-]{20,}", "sk-[REDACTED]", text)
    text = re.sub(r"key=[A-Za-z0-9_\-]{20,}", "key=[REDACTED]", text)
    return text


class GeminiClient:
    """Native Google Gemini client using official google-genai SDK."""

    def __init__(self, config: Optional[ProviderConfig] = None) -> None:
        self.config = config or ProviderConfig(provider_name="gemini")
        self.api_key = (
            self.config.api_key
            or os.environ.get("REPAIR_LLM_API_KEY")   # the Gemini key is read only by the budget proxy (Prompt 28)
        )
        self.model_name = (
            os.environ.get("GEMINI_MODEL")
            or self.config.model_name
            or "gemini-2.5-flash"
        )
        temp_env = os.environ.get("GEMINI_TEMPERATURE")
        self.temperature = float(temp_env) if temp_env is not None else self.config.temperature
        tokens_env = os.environ.get("GEMINI_MAX_OUTPUT_TOKENS")
        self.max_output_tokens = int(tokens_env) if tokens_env else self.config.max_output_tokens
        self.timeout_seconds = self.config.timeout_seconds
        self.max_retries = self.config.max_retries
        self.provider_label = ProviderType.LIVE_GEMINI.value

        self._sdk_client: Any = None
        if self.api_key:
            try:
                from google import genai
                self._sdk_client = genai.Client(api_key=self.api_key)
            except Exception as exc:
                logger.warning("Failed initializing google-genai Client: %s", _redact_secrets(str(exc)))
                self._sdk_client = None

    def is_configured(self) -> bool:
        """Return True if Gemini API key is present."""
        return bool(self.api_key and self.api_key.strip() and self._sdk_client is not None)

    async def health_check(self) -> HealthCheckResult:
        """Probe Gemini API availability, credentials, and model accessibility."""
        if not self.api_key or not self.api_key.strip():
            return HealthCheckResult(
                provider_type=self.provider_label,
                status=HealthStatus.UNCONFIGURED,
                model_name=self.model_name,
                message="GEMINI_API_KEY is not configured.",
                details={"configured": False},
            )

        if not self._sdk_client:
            return HealthCheckResult(
                provider_type=self.provider_label,
                status=HealthStatus.ERROR,
                model_name=self.model_name,
                message="google-genai SDK client could not be initialized.",
                details={"configured": False},
            )

        # Asynchronously probe model availability and generation capability
        def _probe() -> HealthCheckResult:
            try:
                from google.genai import types
                # Probe with lightweight generation check
                self._sdk_client.models.generate_content(
                    model=self.model_name,
                    contents="ping",
                    config=types.GenerateContentConfig(max_output_tokens=1),
                )
                return HealthCheckResult(
                    provider_type=self.provider_label,
                    status=HealthStatus.READY,
                    model_name=self.model_name,
                    message=f"Gemini API ready (model: {self.model_name}).",
                    details={"model": self.model_name, "provider": "google-genai"},
                )
            except Exception as exc:
                err_str = _redact_secrets(str(exc))
                if "403" in err_str or "PERMISSION_DENIED" in err_str:
                    return HealthCheckResult(
                        provider_type=self.provider_label,
                        status=HealthStatus.BLOCKED,
                        model_name=self.model_name,
                        message=f"Gemini API BLOCKED: Project permissions or billing required ({err_str[:200]}).",
                        details={"error": err_str, "error_code": 403},
                    )
                if "401" in err_str or "API_KEY_INVALID" in err_str:
                    return HealthCheckResult(
                        provider_type=self.provider_label,
                        status=HealthStatus.BLOCKED,
                        model_name=self.model_name,
                        message="Gemini API BLOCKED: Invalid API key.",
                        details={"error": err_str, "error_code": 401},
                    )
                return HealthCheckResult(
                    provider_type=self.provider_label,
                    status=HealthStatus.ERROR,
                    model_name=self.model_name,
                    message=f"Gemini health check error: {err_str[:200]}",
                    details={"error": err_str},
                )

        return await asyncio.to_thread(_probe)

    def get_model_info(self) -> Dict[str, Any]:
        """Return metadata describing the Gemini provider and active configuration."""
        return {
            "provider_label": self.provider_label,
            "provider_name": "gemini",
            "model_name": self.model_name,
            "temperature": self.temperature,
            "max_output_tokens": self.max_output_tokens,
            "is_configured": self.is_configured(),
        }

    async def generate(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        """Send multi-turn messages to Gemini API and parse structured response."""
        if not self.is_configured():
            from replaysmith.engine.repair.provider.client import ProviderNotConfiguredError
            raise ProviderNotConfiguredError(
                "PROVIDER_NOT_CONFIGURED: Gemini API credentials are not set or client unavailable."
            )

        from google.genai import types

        # Build contents and system instruction
        system_instructions: List[str] = []
        contents: List[types.Content] = []

        for msg in messages:
            if msg.role == LLMRole.SYSTEM:
                if msg.content:
                    system_instructions.append(msg.content)
            elif msg.role == LLMRole.USER:
                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=msg.content or "")],
                    )
                )
            elif msg.role == LLMRole.ASSISTANT:
                parts: List[types.Part] = []
                if msg.content:
                    parts.append(types.Part.from_text(text=msg.content))
                if msg.tool_calls:
                    for tc in msg.tool_calls:
                        parts.append(
                            types.Part.from_function_call(
                                name=tc.tool_name,
                                args=tc.arguments if isinstance(tc.arguments, dict) else {},
                            )
                        )
                if parts:
                    contents.append(types.Content(role="model", parts=parts))
            elif msg.role == LLMRole.TOOL:
                tool_resp_data: Dict[str, Any] = {}
                if msg.content:
                    try:
                        tool_resp_data = json.loads(msg.content)
                    except Exception:
                        tool_resp_data = {"output": msg.content}
                contents.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_function_response(
                                name=msg.name or "unknown_tool",
                                response=tool_resp_data if isinstance(tool_resp_data, dict) else {"result": tool_resp_data},
                            )
                        ],
                    )
                )

        # Convert tool schemas
        gemini_tools = None
        if tools:
            func_decls = []
            for t in tools:
                fn = t.get("function", t)
                func_decls.append(fn)
            gemini_tools = [types.Tool(function_declarations=func_decls)]

        sys_inst = "\n\n".join(system_instructions) if system_instructions else None
        eff_temp = temperature if temperature is not None else self.temperature
        eff_max_tokens = max_tokens or self.max_output_tokens

        config_kwargs: Dict[str, Any] = {
            "temperature": eff_temp,
        }
        if sys_inst:
            config_kwargs["system_instruction"] = sys_inst
        if eff_max_tokens:
            config_kwargs["max_output_tokens"] = eff_max_tokens
        if gemini_tools:
            config_kwargs["tools"] = gemini_tools

        gen_config = types.GenerateContentConfig(**config_kwargs)

        start_time = time.perf_counter()

        def _call_api() -> Any:
            return self._sdk_client.models.generate_content(
                model=self.model_name,
                contents=contents,
                config=gen_config,
            )

        # Retries with exponential backoff on transient errors
        last_error = None
        for attempt in range(self.max_retries + 1):
            try:
                raw_resp = await asyncio.to_thread(_call_api)
                latency = round(time.perf_counter() - start_time, 3)

                # Parse candidates
                content_text: Optional[str] = None
                tool_calls: List[ToolCall] = []

                if raw_resp.candidates:
                    candidate = raw_resp.candidates[0]
                    if candidate.content and candidate.content.parts:
                        text_parts = []
                        for part in candidate.content.parts:
                            if part.text:
                                text_parts.append(part.text)
                            if part.function_call:
                                fc = part.function_call
                                tool_calls.append(
                                    ToolCall(
                                        call_id=f"call_{fc.name}_{len(tool_calls)}",
                                        tool_name=fc.name,
                                        arguments=dict(fc.args) if fc.args else {},
                                    )
                                )
                        if text_parts:
                            content_text = "".join(text_parts)

                # Token usage
                usage = TokenUsage()
                if hasattr(raw_resp, "usage_metadata") and raw_resp.usage_metadata:
                    um = raw_resp.usage_metadata
                    usage = TokenUsage(
                        prompt_tokens=getattr(um, "prompt_token_count", 0) or 0,
                        completion_tokens=getattr(um, "candidates_token_count", 0) or 0,
                        total_tokens=getattr(um, "total_token_count", 0) or 0,
                    )

                return LLMResponse(
                    provider_label=self.provider_label,
                    content=content_text,
                    tool_calls=tool_calls,
                    finish_reason="stop",
                    usage=usage,
                    model=self.model_name,
                    latency_seconds=latency,
                )

            except Exception as exc:
                sanitized_err = _redact_secrets(str(exc))
                logger.warning(
                    "Gemini API attempt %d/%d failed: %s",
                    attempt + 1,
                    self.max_retries + 1,
                    sanitized_err,
                )
                last_error = exc
                if "403" in sanitized_err or "401" in sanitized_err:
                    # Non-transient authorization error
                    from replaysmith.engine.repair.provider.client import ProviderError
                    raise ProviderError(f"Gemini API authorization failure: {sanitized_err}")

                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2 ** attempt))

        from replaysmith.engine.repair.provider.client import ProviderError
        raise ProviderError(f"Gemini request failed after {self.max_retries} retries: {_redact_secrets(str(last_error))}")

    async def generate_structured(
        self,
        messages: List[LLMMessage],
        schema: Optional[Type[Any]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        """Request structured JSON response adhering to Pydantic schema."""
        if not self.is_configured():
            from replaysmith.engine.repair.provider.client import ProviderNotConfiguredError
            raise ProviderNotConfiguredError("Gemini client not configured.")

        from google.genai import types

        system_instructions: List[str] = []
        contents: List[types.Content] = []
        for msg in messages:
            if msg.role == LLMRole.SYSTEM:
                if msg.content:
                    system_instructions.append(msg.content)
            elif msg.role == LLMRole.USER:
                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=msg.content or "")],
                    )
                )

        sys_inst = "\n\n".join(system_instructions) if system_instructions else None
        eff_temp = temperature if temperature is not None else self.temperature

        config_kwargs: Dict[str, Any] = {
            "temperature": eff_temp,
            "response_mime_type": "application/json",
        }
        if schema:
            config_kwargs["response_schema"] = schema
        if sys_inst:
            config_kwargs["system_instruction"] = sys_inst
        if max_tokens:
            config_kwargs["max_output_tokens"] = max_tokens

        gen_config = types.GenerateContentConfig(**config_kwargs)
        start_time = time.perf_counter()

        def _call_api() -> Any:
            return self._sdk_client.models.generate_content(
                model=self.model_name,
                contents=contents,
                config=gen_config,
            )

        raw_resp = await asyncio.to_thread(_call_api)
        latency = round(time.perf_counter() - start_time, 3)

        raw_text = raw_resp.text or ""
        parsed_data = None
        try:
            parsed_data = json.loads(raw_text)
        except Exception:
            parsed_data = {"raw_json": raw_text}

        usage = TokenUsage()
        if hasattr(raw_resp, "usage_metadata") and raw_resp.usage_metadata:
            um = raw_resp.usage_metadata
            usage = TokenUsage(
                prompt_tokens=getattr(um, "prompt_token_count", 0) or 0,
                completion_tokens=getattr(um, "candidates_token_count", 0) or 0,
                total_tokens=getattr(um, "total_token_count", 0) or 0,
            )

        return LLMResponse(
            provider_label=self.provider_label,
            content=raw_text,
            structured_data=parsed_data,
            finish_reason="stop",
            usage=usage,
            model=self.model_name,
            latency_seconds=latency,
        )

    async def request_tool_calls(
        self,
        messages: List[LLMMessage],
        tools: List[Dict[str, Any]],
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """Issue tool calling request to Gemini."""
        return await self.generate(messages=messages, tools=tools, temperature=temperature)

    async def submit_tool_results(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """Submit tool response results back to Gemini for next reasoning step."""
        return await self.generate(messages=messages, tools=tools, temperature=temperature)
