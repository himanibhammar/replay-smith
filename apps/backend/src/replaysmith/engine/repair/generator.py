"""Provider-independent candidate patch generation interface and implementations."""

from abc import ABC, abstractmethod
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional
import httpx

from replaysmith.engine.repair.diff_validator import DiffValidationError, DiffValidator
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    RepairConfiguration,
    RepairContext,
)

logger = logging.getLogger("replaysmith.repair.generator")


class RepairProviderNotConfiguredError(RuntimeError):
    """Raised when an APR operation requires a model provider but none is configured."""
    pass


class PatchGenerator(ABC):
    """Abstract interface for candidate patch generation providers."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if required provider API keys and settings are active."""
        pass

    @abstractmethod
    async def generate_candidates(
        self,
        context: RepairContext,
        config: RepairConfiguration,
    ) -> List[PatchCandidate]:
        """Generate candidate patches based on provided RepairContext."""
        pass


class UnconfiguredPatchGenerator(PatchGenerator):
    """Fallback generator indicating that no LLM provider has been configured."""

    def __init__(self, message: Optional[str] = None) -> None:
        self.message = message or (
            "REPAIR_PROVIDER_NOT_CONFIGURED: No LLM provider or API key is configured. "
            "Set REPAIR_PROVIDER ('openai', 'gemini', or 'mock') and provider credentials in environment."
        )

    def is_configured(self) -> bool:
        return False

    async def generate_candidates(
        self,
        context: RepairContext,
        config: RepairConfiguration,
    ) -> List[PatchCandidate]:
        logger.error(self.message)
        raise RepairProviderNotConfiguredError(self.message)


class MockPatchGenerator(PatchGenerator):
    """Deterministic mock generator for testing, offline benchmarks, and test suites."""

    def __init__(self, registered_candidates: Optional[List[PatchCandidate]] = None) -> None:
        self.registered_candidates = registered_candidates or []

    def is_configured(self) -> bool:
        return True

    def register_candidate(self, candidate: PatchCandidate) -> None:
        """Register a specific candidate patch to return."""
        self.registered_candidates.append(candidate)

    async def generate_candidates(
        self,
        context: RepairContext,
        config: RepairConfiguration,
    ) -> List[PatchCandidate]:
        if self.registered_candidates:
            return self.registered_candidates[: config.max_candidates]

        # Generate a candidate based on DemoShop BUG-001 if applicable
        candidates: List[PatchCandidate] = []
        if "checkout_service.py" in context.source_code_context or any(
            "checkout_service.py" in str(l.get("file_path")) for l in context.suspicious_locations
        ):
            # Formulate the mathematically sound fix for BUG-001
            diff_text = (
                "--- a/demo_shop/services/checkout_service.py\n"
                "+++ b/demo_shop/services/checkout_service.py\n"
                "@@ -128,7 +128,7 @@\n"
                "-            if settings.bug_mode and coupon.discount_type == \"fixed_amount\":\n"
                "-                discount_amount = (subtotal * coupon.discount_value) / Decimal(\"100.00\")\n"
                "-                if discount_amount > subtotal:\n"
                "-                    raise HTTPException(status_code=500, detail=\"discount exceeds subtotal\")\n"
                "+            if False:\n"
                "+                pass\n"
                "             else:\n"
                "                 discount_amount = self.coupon_service.calculate_discount(coupon, subtotal)\n"
            )
            # Validate through DiffValidator
            val_res = DiffValidator.validate_diff(
                diff_text,
                synthesized_test_path=context.synthesized_test_path,
            )
            candidate = PatchCandidate(
                repair_id=context.repair_id,
                candidate_description="Correct fixed-amount coupon calculation by delegating to calculate_discount",
                hypothesis="BUG-001 causes fixed discount to be computed as percentage exceeding subtotal.",
                unified_diff=diff_text,
                files_changed=val_res.files_changed,
                lines_added=val_res.lines_added,
                lines_removed=val_res.lines_removed,
                generation_provider="mock",
                model_metadata={"mode": "deterministic_mock"},
                source_revision=context.source_revision,
                validation_status=CandidateValidationStatus.GENERATED,
            )
            candidates.append(candidate)
        else:
            # Generic mock candidate for unit testing and offline development
            diff_text = (
                "--- a/demo_shop/services/checkout_service.py\n"
                "+++ b/demo_shop/services/checkout_service.py\n"
                "@@ -10,3 +10,3 @@\n"
                "-# placeholder\n"
                "+# repaired placeholder\n"
            )
            val_res = DiffValidator.validate_diff(
                diff_text,
                synthesized_test_path=context.synthesized_test_path,
            )
            candidate = PatchCandidate(
                repair_id=context.repair_id,
                candidate_description="Mock generic repair candidate",
                hypothesis="Generic placeholder hypothesis",
                unified_diff=diff_text,
                files_changed=val_res.files_changed,
                lines_added=val_res.lines_added,
                lines_removed=val_res.lines_removed,
                generation_provider="mock",
                model_metadata={"mode": "generic_mock"},
                source_revision=context.source_revision,
                validation_status=CandidateValidationStatus.GENERATED,
            )
            candidates.append(candidate)

        return candidates[: config.max_candidates]


class LLMPatchGenerator(PatchGenerator):
    """Generic LLM-backed patch generator supporting OpenAI/Gemini/Anthropic compatible APIs."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        provider_name: str = "openai",
        timeout_seconds: float = 60.0,
    ) -> None:
        self.provider_name = provider_name
        self.api_key = api_key or os.environ.get("REPAIR_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        self.base_url = (base_url or os.environ.get("REPAIR_LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.model_name = model_name or os.environ.get("REPAIR_LLM_MODEL") or "gpt-4o"
        self.timeout_seconds = timeout_seconds

    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    async def generate_candidates(
        self,
        context: RepairContext,
        config: RepairConfiguration,
    ) -> List[PatchCandidate]:
        if not self.is_configured():
            raise RepairProviderNotConfiguredError(
                f"REPAIR_PROVIDER_NOT_CONFIGURED: Missing API key for {self.provider_name}. "
                "Set REPAIR_LLM_API_KEY or OPENAI_API_KEY."
            )

        prompt = self._construct_prompt(context, config)
        system_instruction = (
            "You are an automated program repair engineer in the ReplaySmith research platform. "
            "Your task is to analyze failing execution evidence, fault localization rankings, and source code, "
            "then generate a minimal, syntactically valid unified diff patch that fixes the defect without side effects. "
            "You MUST output valid JSON only matching the requested schema."
        )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": prompt},
            ],
            "temperature": config.temperature,
            "response_format": {"type": "json_object"},
        }

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            try:
                resp = await client.post(f"{self.base_url}/chat/completions", headers=headers, json=body)
                if resp.status_code != 200:
                    logger.error("LLM provider returned HTTP %d: %s", resp.status_code, resp.text)
                    raise RuntimeError(f"LLM provider error (HTTP {resp.status_code}): {resp.text}")
                data = resp.json()
            except Exception as exc:
                logger.error("Failed communicating with LLM provider: %s", exc)
                raise

        content = data["choices"][0]["message"]["content"]
        return self._parse_llm_response(content, context)

    def _construct_prompt(self, context: RepairContext, config: RepairConfiguration) -> str:
        """Assemble structured prompt with failure evidence, tie group information, and constraints."""
        tie_caution = ""
        if context.highest_tie_group_size > 1:
            tie_caution = (
                f"\nIMPORTANT LOCALIZATION CAUTION:\n"
                f"The highest Ochiai score is shared by an equivalence class of {context.highest_tie_group_size} statements.\n"
                f"The localization spectrum CANNOT distinguish which line in this group is the true defect.\n"
                f"Inspect the complete block of code, not just line 1 of the tie group.\n"
            )

        source_blocks = []
        for path, code in context.source_code_context.items():
            source_blocks.append(f"File: {path}\n```python\n{code}\n```")

        prompt = f"""
# Automated Program Repair Request (Repair ID: {context.repair_id})

## 1. Demonstrated Failure Evidence
- Structural Failure Fingerprint: {context.failure_fingerprint}
- Failure Category: {context.failure_category}
- Trigger Interaction Indices: {context.trigger_interactions}
- Setup Interaction Indices: {context.setup_interactions}
- Symptom Interaction Indices (NOT root cause): {context.symptom_interactions}

## 2. Regression Test and Assertions
The patch will be validated against this synthesized regression test:
Path: {context.synthesized_test_path} (Hash: {context.synthesized_test_hash[:16]}...)
Key Assertions:
{chr(10).join(f"- {a}" for a in context.test_assertions[:10])}

## 3. Fault Localization Rankings
{tie_caution}
Top suspicious locations:
{json.dumps(context.suspicious_locations[:5], indent=2)}

## 4. Source Code Context
{chr(10).join(source_blocks)}

## 5. Explicit Patch Constraints
1. Generate a MINIMAL unified diff patch.
2. The patch MUST be in valid unified diff format (with `--- a/...`, `+++ b/...`, `@@ ... @@`).
3. Only modify files within the target repository.
4. DO NOT modify any test files, benchmarks, or storage directories.
5. All existing test cases in the test suite must continue to pass.

Output valid JSON with the following keys:
{{
  "defect_explanation": "Short summary of defect",
  "hypothesis": "Root-cause hypothesis explaining the error",
  "files_to_modify": ["relative/path/to/file.py"],
  "unified_diff": "--- a/...\n+++ b/...\n@@ ... @@\n...",
  "expected_behavior": "How the application behaves after patch",
  "potential_side_effects": "Potential risks or side-effects"
}}
"""
        return prompt

    def _parse_llm_response(self, content: str, context: RepairContext) -> List[PatchCandidate]:
        """Parse structured JSON from model and validate candidate diff."""
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            logger.error("Failed to parse JSON response from LLM: %s", exc)
            return []

        diff_text = parsed.get("unified_diff", "")
        desc = parsed.get("defect_explanation", "LLM-generated patch")
        hypothesis = parsed.get("hypothesis", "")

        val_res = DiffValidator.validate_diff(
            diff_text,
            synthesized_test_path=context.synthesized_test_path,
        )

        candidate = PatchCandidate(
            repair_id=context.repair_id,
            candidate_description=desc,
            hypothesis=hypothesis,
            unified_diff=diff_text,
            files_changed=val_res.files_changed,
            lines_added=val_res.lines_added,
            lines_removed=val_res.lines_removed,
            generation_provider=self.provider_name,
            model_metadata={"model": self.model_name},
            source_revision=context.source_revision,
            validation_status=CandidateValidationStatus.GENERATED if val_res.is_valid else CandidateValidationStatus.REJECTED,
            rejection_reason=val_res.rejection_reason,
        )
        return [candidate]


class PatchGeneratorFactory:
    """Factory creating appropriate PatchGenerator based on configuration and environment."""

    @classmethod
    def get_generator(cls, config: Optional[RepairConfiguration] = None) -> PatchGenerator:
        provider = (config.provider_name if config and config.provider_name else os.environ.get("REPAIR_PROVIDER", "")).lower()

        if provider == "mock":
            return MockPatchGenerator()

        if provider in ("openai", "llm"):
            gen = LLMPatchGenerator(
                provider_name=provider,
                model_name=config.model_name if config else None,
            )
            if gen.is_configured():
                return gen
            return UnconfiguredPatchGenerator(
                f"REPAIR_PROVIDER_NOT_CONFIGURED: {provider} provider requested but API key is missing."
            )

        # Check if environment provides an active API key
        if os.environ.get("OPENAI_API_KEY") or os.environ.get("REPAIR_LLM_API_KEY"):
            return LLMPatchGenerator(model_name=config.model_name if config else None)

        # Default to unconfigured provider with clear messaging
        return UnconfiguredPatchGenerator()
