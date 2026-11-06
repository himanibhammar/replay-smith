"""Application state manager orchestrating deterministic resets before replay."""

import logging
from typing import Optional

from replaysmith.engine.replay.environment.target_environment import TargetEnvironment
from replaysmith.engine.replay.models.configuration import StateResetStrategyType
from replaysmith.engine.replay.state.reset_strategy import (
    AdminEndpointResetStrategy,
    NoopResetStrategy,
    ResetResult,
    ResetStrategy,
)

logger = logging.getLogger("replaysmith.replay.state_manager")


class StateResetError(RuntimeError):
    """Raised when pre-replay application state reset fails."""

    def __init__(self, message: str, result: ResetResult):
        super().__init__(f"Pre-replay state reset failed: {message}")
        self.result = result


class StateManager:
    """Coordinates deterministic application baseline state resets."""

    def __init__(self, strategy_type: StateResetStrategyType = StateResetStrategyType.ADMIN_ENDPOINT) -> None:
        self.strategy_type = strategy_type
        self.strategy: ResetStrategy = self._resolve_strategy(strategy_type)

    def _resolve_strategy(self, strategy_type: StateResetStrategyType) -> ResetStrategy:
        if strategy_type == StateResetStrategyType.ADMIN_ENDPOINT:
            return AdminEndpointResetStrategy()
        elif strategy_type == StateResetStrategyType.NONE:
            return NoopResetStrategy()
        else:
            return AdminEndpointResetStrategy()

    async def prepare_clean_state(
        self,
        environment: TargetEnvironment,
        seed_id: Optional[str] = None,
    ) -> ResetResult:
        """
        Execute pre-replay state reset, enforcing deterministic baseline.

        Raises StateResetError if the reset operation fails.
        """
        logger.info("Triggering state reset via strategy '%s'", self.strategy_type.value)
        result = await self.strategy.reset(environment=environment, seed_id=seed_id)

        if not result.success:
            logger.error("State reset failed: %s", result.error_message)
            raise StateResetError(result.error_message or "Unknown reset failure", result)

        logger.info("Target state reset successfully in %.2fms", result.duration_ms)
        return result
