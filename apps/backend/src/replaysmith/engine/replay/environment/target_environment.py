"""Abstract base interface for target execution environments."""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional


class TargetEnvironment(ABC):
    """Abstract lifecycle manager for an isolated replay target environment."""

    @abstractmethod
    async def prepare(self) -> None:
        """Initialize or build environment resources prior to launch."""
        pass

    @abstractmethod
    async def start(self, bug_mode: bool = False) -> str:
        """
        Start the target application with specified defect mode.

        Returns base URL/origin (e.g. 'http://localhost:8001').
        """
        pass

    @abstractmethod
    async def wait_ready(self, timeout_seconds: float = 30.0) -> bool:
        """Poll health endpoint until application is ready to accept traffic."""
        pass

    @abstractmethod
    def get_base_url(self) -> str:
        """Return canonical base origin of active environment."""
        pass

    @abstractmethod
    async def reset_state(self, seed_id: Optional[str] = None) -> bool:
        """Trigger application state and database reset to clean baseline."""
        pass

    @abstractmethod
    def get_metadata(self) -> Dict[str, Any]:
        """Return environment provenance and configuration metadata."""
        pass

    @abstractmethod
    async def stop(self) -> None:
        """Gracefully stop target process or container."""
        pass

    @abstractmethod
    async def cleanup(self) -> None:
        """Remove temporary volumes, networks, or process resources."""
        pass
