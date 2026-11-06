"""Replay execution security boundaries, target registry, and network protections."""

from replaysmith.engine.replay.security.network_guard import NetworkGuard, SSRFViolationError
from replaysmith.engine.replay.security.redirect_policy import RedirectSecurityError, RedirectValidator
from replaysmith.engine.replay.security.target_policy import (
    AuthorizedTarget,
    TargetRegistry,
    UnauthorizedTargetError,
)

__all__ = [
    "AuthorizedTarget",
    "TargetRegistry",
    "UnauthorizedTargetError",
    "NetworkGuard",
    "SSRFViolationError",
    "RedirectSecurityError",
    "RedirectValidator",
]
