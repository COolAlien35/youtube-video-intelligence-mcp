"""Test-only outbound socket and inherited credential guards."""

import ipaddress
from collections.abc import Mapping
from urllib.parse import urlsplit


class OutboundNetworkBlockedError(AssertionError):
    pass


def check_host(host):
    if isinstance(host, bytes):
        host = host.decode("ascii")
    if host in {None, "", "localhost"}:
        return
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    # Do not echo hostnames/addresses that could contain user data.
    raise OutboundNetworkBlockedError("Tests may connect only to loopback")


def credential_names(environ: Mapping[str, str]) -> list[str]:
    """Return suspicious variable names only; values must never be logged."""
    suspicious = []
    for name, value in environ.items():
        upper = name.upper()
        relevant = any(
            part in upper
            for part in (
                "GOOGLE_CLIENT_SECRET",
                "GOOGLE_CLIENT_ID",
                "SUPABASE_",
                "TOKEN_KEY",
                "AUTH_JWKS_URL",
                "YOUTUBE_API_KEY",
            )
        )
        if not relevant or not value or value.startswith("FAKE_"):
            continue
        hostname = urlsplit(value).hostname if "://" in value else None
        if hostname and (hostname.endswith(".invalid") or hostname in {"localhost", "127.0.0.1"}):
            continue
        suspicious.append(name)
    return sorted(suspicious)
