"""HTTP redirect evaluation and security policy validation."""

from urllib.parse import urljoin, urlparse

from replaysmith.engine.replay.models.configuration import RedirectPolicy
from replaysmith.engine.replay.security.network_guard import NetworkGuard, SSRFViolationError


class RedirectSecurityError(PermissionError):
    """Raised when an HTTP redirect target violates origin constraints or SSRF protections."""

    def __init__(self, location: str, reason: str):
        super().__init__(f"Redirect to '{location}' rejected: {reason}")
        self.location = location
        self.reason = reason


class RedirectValidator:
    """Validates and sanitizes HTTP redirect destinations."""

    @classmethod
    def resolve_and_validate_redirect(
        cls,
        location: str,
        current_url: str,
        authorized_origin: str,
        policy: RedirectPolicy,
        allow_local_sandbox: bool = False,
    ) -> str:
        """
        Resolve redirect Location relative to current_url and validate against security policy.

        Returns fully resolved and validated destination URL.
        """
        if not location:
            raise RedirectSecurityError(location, "Missing or empty redirect Location header.")

        if policy == RedirectPolicy.DISALLOW:
            raise RedirectSecurityError(location, "Redirects are strictly disallowed by execution policy.")

        # Resolve relative URLs
        resolved_url = urljoin(current_url, location.strip())

        # Enforce same origin if policy is FOLLOW_SAME_ORIGIN
        if policy == RedirectPolicy.FOLLOW_SAME_ORIGIN:
            curr_parsed = urlparse(current_url)
            target_parsed = urlparse(resolved_url)

            curr_origin = f"{curr_parsed.scheme}://{curr_parsed.netloc}".lower()
            target_origin = f"{target_parsed.scheme}://{target_parsed.netloc}".lower()

            if curr_origin != target_origin:
                raise RedirectSecurityError(
                    resolved_url,
                    f"Cross-origin redirect from '{curr_origin}' to '{target_origin}' disallowed by FOLLOW_SAME_ORIGIN policy.",
                )

        # Validate through NetworkGuard
        try:
            NetworkGuard.validate_destination_url(
                url=resolved_url,
                authorized_origin=authorized_origin,
                allow_local_sandbox=allow_local_sandbox,
            )
        except SSRFViolationError as exc:
            raise RedirectSecurityError(resolved_url, str(exc)) from exc

        return resolved_url
