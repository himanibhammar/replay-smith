"""Target application state and database reset strategies."""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field

from replaysmith.engine.replay.environment.target_environment import TargetEnvironment


class ResetResult(BaseModel):
    """Diagnostic outcome of an application state reset operation."""

    success: bool = Field(..., description="Whether state reset succeeded.")
    strategy_name: str = Field(..., description="Name of reset strategy invoked.")
    seed_id: Optional[str] = Field(default=None, description="Applied seed or fixture dataset identifier.")
    duration_ms: float = Field(default=0.0, ge=0.0, description="Latency of reset execution in milliseconds.")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Reset metrics or table counts.")
    error_message: Optional[str] = Field(default=None, description="Diagnostic error detail if reset failed.")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ResetStrategy(ABC):
    """Abstract strategy for returning a target system to its baseline state."""

    @abstractmethod
    async def reset(
        self,
        environment: TargetEnvironment,
        seed_id: Optional[str] = None,
    ) -> ResetResult:
        """Execute state reset against environment."""
        pass


class AdminEndpointResetStrategy(ResetStrategy):
    """Resets application state by invoking environment's administrative reset mechanism."""

    async def reset(
        self,
        environment: TargetEnvironment,
        seed_id: Optional[str] = None,
    ) -> ResetResult:
        import time
        start = time.perf_counter()
        try:
            ok = await environment.reset_state(seed_id=seed_id)
            elapsed_ms = (time.perf_counter() - start) * 1000
            if ok:
                return ResetResult(
                    success=True,
                    strategy_name="ADMIN_ENDPOINT",
                    seed_id=seed_id or "default_seed",
                    duration_ms=round(elapsed_ms, 2),
                    metadata={"target_url": environment.get_base_url()},
                )
            else:
                return ResetResult(
                    success=False,
                    strategy_name="ADMIN_ENDPOINT",
                    seed_id=seed_id,
                    duration_ms=round(elapsed_ms, 2),
                    error_message="Environment reset_state() reported failure.",
                )
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start) * 1000
            return ResetResult(
                success=False,
                strategy_name="ADMIN_ENDPOINT",
                seed_id=seed_id,
                duration_ms=round(elapsed_ms, 2),
                error_message=str(exc),
            )


class NoopResetStrategy(ResetStrategy):
    """Skips state reset (used when target state is externally managed)."""

    async def reset(
        self,
        environment: TargetEnvironment,
        seed_id: Optional[str] = None,
    ) -> ResetResult:
        return ResetResult(
            success=True,
            strategy_name="NONE",
            seed_id=seed_id,
            duration_ms=0.0,
            metadata={"notice": "State reset bypassed by configuration"},
        )
