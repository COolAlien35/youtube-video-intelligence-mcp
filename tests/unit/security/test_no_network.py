import os
import socket

import pytest
from tests.support.offline_guard import OutboundNetworkBlockedError, check_host, credential_names


@pytest.mark.parametrize("op", ["connect", "connect_ex", "sendto", "dns"])
def test_actual_outbound_operations_fail_without_network(op):
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock,
        pytest.raises(OutboundNetworkBlockedError),
    ):
        if op == "sendto":
            sock.sendto(b"synthetic", ("192.0.2.1", 443))
        elif op == "dns":
            socket.getaddrinfo("google.invalid", 443)
        else:
            getattr(sock, op)(("192.0.2.1", 443))


def test_ipv6_and_loopback_and_environment_are_explicitly_checked():
    for host in ("localhost", "127.0.0.1", "::1"):
        check_host(host)
    with pytest.raises(OutboundNetworkBlockedError):
        check_host("2001:db8::1")
    assert credential_names(os.environ) == []
    assert credential_names({"YT_INTEL_GOOGLE_CLIENT_SECRET": "untrusted-test-value"}) == [
        "YT_INTEL_GOOGLE_CLIENT_SECRET",
    ]
    assert (
        credential_names(
            {
                "YT_INTEL_GOOGLE_CLIENT_SECRET": "FAKE_secret",
                "SUPABASE_URL": "https://supabase.example.invalid",
            }
        )
        == []
    )
