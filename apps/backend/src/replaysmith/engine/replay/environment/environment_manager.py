"""Environment manager factory selecting and initializing target adapters."""

import logging
from typing import Optional
from replaysmith.engine.replay.environment.docker_adapter import DockerEnvironmentAdapter
from replaysmith.engine.replay.environment.local_adapter import (
    InProcessEnvironmentAdapter,
    LocalProcessEnvironmentAdapter,
)
from replaysmith.engine.replay.environment.target_environment import TargetEnvironment
from replaysmith.engine.replay.models.configuration import ExecutionMode, ReplayConfiguration

logger = logging.getLogger("replaysmith.replay.environment_manager")


class EnvironmentManager:
    """Manages target execution environment selection and lifecycle."""

    @classmethod
    def create_environment(cls, config: ReplayConfiguration) -> TargetEnvironment:
        """Instantiate the appropriate target adapter based on configuration."""
        mode = config.execution_mode

        if mode == ExecutionMode.DOCKER:
            if DockerEnvironmentAdapter.is_docker_available():
                logger.info("Initializing DockerEnvironmentAdapter for replay %s", config.replay_id)
                return DockerEnvironmentAdapter(
                    host_port=8001,
                    container_port=8000,
                )
            else:
                logger.warning(
                    "Docker daemon unavailable. Falling back to InProcessEnvironmentAdapter for replay %s",
                    config.replay_id,
                )
                return InProcessEnvironmentAdapter(base_url=config.authorized_target_origin)

        elif mode == ExecutionMode.LOCAL_PROCESS:
            return LocalProcessEnvironmentAdapter(port=8001)

        elif mode == ExecutionMode.IN_PROCESS:
            return InProcessEnvironmentAdapter(base_url=config.authorized_target_origin)

        else:
            # Default fallback for testing and sandbox execution
            return InProcessEnvironmentAdapter(base_url=config.authorized_target_origin)
