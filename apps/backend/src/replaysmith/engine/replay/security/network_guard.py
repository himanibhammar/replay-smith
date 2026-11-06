"""Network guard protecting replay executions against SSRF, cloud metadata access, and unauthorized destinations."""

import ipaddress
import logging
import socket
from typing import Optional
from urllib.parse import urlparse

logger = logging.getLogger("replaysmith.replay.security")

# Cloud metadata addresses that must never be accessed under any circumstances
BLOCKED_CLOUD_METADATA_IPS = {
    ipaddress.ip_network("169.254.169.254/32"),  # AWS/Azure/GCP/OpenStack metadata
    ipaddress.ip_network("169.254.0.0/16"),      # IPv4 Link-local subnet
    ipaddress.ip_network("fe80::/10"),           # IPv6 Link-local subnet
}

FORBIDDEN_HOSTNAMES = {
    "metadata.google.internal",
    "instance-data",
    "169.254.169.254",
}


class SSRFViolationError(PermissionError):
    """Raised when an HTTP destination violates SSRF or network isolation boundaries."""

    def __init__(self, url: str, reason: str):
        super().__init__(f"Security violation for destination '{url}': {reason}")
        self.url = url
        self.reason = reason


class NetworkGuard:
    """Validates destinations, resolves DNS, and enforces network isolation boundaries."""

    @classmethod
    def is_cloud_metadata(cls, ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        """Check if an IP belongs to a cloud metadata or link-local subnet."""
        return any(ip in net for net in BLOCKED_CLOUD_METADATA_IPS)

    @classmethod
    def is_private_or_loopback(cls, ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        """Check if an IP is loopback or in an RFC 1918 private subnet."""
        return ip.is_loopback or ip.is_private or ip.is_reserved

    @classmethod
    def validate_destination_url(
        cls,
        url: str,
        authorized_origin: str,
        allow_local_sandbox: bool = False,
    ) -> str:
        """
        Validate that the target URL conforms to security boundaries and matches authorized origin.

        Returns canonicalized validated URL or raises SSRFViolationError.
        """
        clean_url = url.strip()
        parsed = urlparse(clean_url)

        # 1. Enforce HTTP/HTTPS scheme
        if parsed.scheme.lower() not in ("http", "https"):
            raise SSRFViolationError(url, f"Forbidden scheme '{parsed.scheme}'. Only http and https are allowed.")

        # 2. Block userinfo embedding (e.g. http://user:pass@host)
        if parsed.username or parsed.password:
            raise SSRFViolationError(url, "Embedded credentials (userinfo) in destination URL are strictly forbidden.")

        # 3. Hostname inspection
        hostname = (parsed.hostname or "").lower()
        if not hostname:
            raise SSRFViolationError(url, "Destination URL is missing a valid host.")

        if hostname in FORBIDDEN_HOSTNAMES:
            raise SSRFViolationError(url, f"Access to cloud metadata host '{hostname}' is blocked.")

        # 4. Origin Matching
        auth_parsed = urlparse(authorized_origin.strip().rstrip("/"))
        auth_scheme = auth_parsed.scheme.lower()
        auth_hostname = (auth_parsed.hostname or "").lower()
        auth_port = auth_parsed.port or (443 if auth_scheme == "https" else 80)
        req_port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)

        # Strict origin matching
        if parsed.scheme.lower() != auth_scheme:
            raise SSRFViolationError(
                url, f"Destination scheme '{parsed.scheme}' does not match authorized origin scheme '{auth_scheme}'."
            )

        if hostname != auth_hostname:
            # Allow loopback equivalence (localhost <-> 127.0.0.1) only if local sandbox is explicitly allowed
            is_loopback_pair = {hostname, auth_hostname}.issubset({"localhost", "127.0.0.1"})
            if not (allow_local_sandbox and is_loopback_pair):
                raise SSRFViolationError(
                    url, f"Destination host '{hostname}' does not match authorized origin host '{auth_hostname}'."
                )

        if req_port != auth_port:
            raise SSRFViolationError(
                url, f"Destination port {req_port} does not match authorized origin port {auth_port}."
            )

        # 5. IP / DNS Resolution validation
        try:
            # Check if host is a literal IP address
            ip = ipaddress.ip_address(hostname)
            cls._check_ip_security(ip, allow_local_sandbox, url)
        except ValueError:
            # Host is a domain name. Resolve DNS and inspect resolved addresses.
            cls._resolve_and_check_dns(hostname, allow_local_sandbox, url)

        return clean_url

    @classmethod
    def _check_ip_security(
        cls,
        ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
        allow_local_sandbox: bool,
        url: str,
    ) -> None:
        """Inspect a concrete IP address against security policy."""
        if cls.is_cloud_metadata(ip):
            raise SSRFViolationError(url, f"Resolved IP {ip} is in a blocked link-local/metadata subnet.")

        if ip.is_multicast:
            raise SSRFViolationError(url, f"Resolved IP {ip} is a multicast address.")

        if cls.is_private_or_loopback(ip):
            if not allow_local_sandbox:
                raise SSRFViolationError(
                    url,
                    f"Resolved IP {ip} is in a private/loopback subnet and target is not an authorized local sandbox.",
                )

    @classmethod
    def _resolve_and_check_dns(
        cls,
        hostname: str,
        allow_local_sandbox: bool,
        url: str,
    ) -> None:
        """Perform DNS pre-flight resolution check to detect SSRF or metadata targets."""
        # Special local aliases bypass DNS resolution check
        if allow_local_sandbox and hostname in ("localhost", "demoshop"):
            return

        try:
            addr_info = socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
            for item in addr_info:
                sockaddr = item[4]
                ip_str = sockaddr[0]
                ip = ipaddress.ip_address(ip_str)
                cls._check_ip_security(ip, allow_local_sandbox, url)
        except socket.gaierror as exc:
            # DNS resolution failure
            logger.warning("DNS resolution failed for host '%s': %s", hostname, exc)
            if not allow_local_sandbox:
                raise SSRFViolationError(url, f"DNS resolution failed for '{hostname}': {exc}")
