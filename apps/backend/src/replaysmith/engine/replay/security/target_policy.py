"""Authorized target registry and destination access policy."""

from typing import Dict, List, Optional
from urllib.parse import urlparse
from pydantic import BaseModel, Field


class UnauthorizedTargetError(ValueError):
    """Raised when an HTTP request attempts to access an unauthorized target origin."""

    def __init__(self, target_origin: str, message: str = ""):
        super().__init__(
            f"Unauthorized target destination: '{target_origin}'. {message}".strip()
        )
        self.target_origin = target_origin


class AuthorizedTarget(BaseModel):
    """Specification of an explicitly authorized target system for replay."""

    name: str = Field(..., description="Descriptive label for target (e.g. 'DemoShop Benchmark').")
    origin: str = Field(..., description="Canonical base origin (e.g. 'http://localhost:8001').")
    is_local_sandbox: bool = Field(
        default=True,
        description="Whether target is an isolated local sandbox container or process.",
    )
    allowed_ports: List[int] = Field(
        default_factory=list,
        description="Explicitly permitted destination TCP ports (empty allows port from origin).",
    )
    description: Optional[str] = None


class TargetRegistry:
    """In-memory registry of authorized replay destination origins."""

    def __init__(self) -> None:
        self._targets: Dict[str, AuthorizedTarget] = {}
        # Register standard local sandbox defaults
        self.register(
            AuthorizedTarget(
                name="DemoShop Benchmark Local 8001",
                origin="http://localhost:8001",
                is_local_sandbox=True,
                allowed_ports=[8001],
                description="DemoShop reference benchmark on port 8001",
            )
        )
        self.register(
            AuthorizedTarget(
                name="DemoShop Benchmark Loopback 8001",
                origin="http://127.0.0.1:8001",
                is_local_sandbox=True,
                allowed_ports=[8001],
                description="DemoShop loopback on port 8001",
            )
        )
        self.register(
            AuthorizedTarget(
                name="DemoShop Docker Container 8000",
                origin="http://demoshop:8000",
                is_local_sandbox=True,
                allowed_ports=[8000],
                description="DemoShop container on isolated docker network",
            )
        )

    def register(self, target: AuthorizedTarget) -> None:
        """Register or update an authorized target."""
        clean_origin = target.origin.strip().rstrip("/").lower()
        self._targets[clean_origin] = target

    def is_authorized(self, origin: str) -> bool:
        """Check if an origin is registered."""
        clean = origin.strip().rstrip("/").lower()
        return clean in self._targets

    def get_target(self, origin: str) -> Optional[AuthorizedTarget]:
        """Retrieve target descriptor for origin."""
        clean = origin.strip().rstrip("/").lower()
        return self._targets.get(clean)

    def validate_origin(self, origin: str) -> AuthorizedTarget:
        """Enforce that origin is explicitly registered and return its descriptor."""
        clean = origin.strip().rstrip("/").lower()
        target = self.get_target(clean)
        if not target:
            raise UnauthorizedTargetError(
                origin, "Target origin is not registered in the Authorized Target Registry."
            )
        return target
