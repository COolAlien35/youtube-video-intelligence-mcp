import os
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.support.fake_issuer import FakeIssuer
from tests.support.offline_guard import check_host, credential_names
from yt_intel.common.clock import FakeClock
from yt_intel.config import get_settings
from yt_intel.provider.account_fixture import FixtureAccountProvider
from yt_intel.provider.fixture import FixtureProvider

ROOT = Path(__file__).resolve().parent


@pytest.fixture(autouse=True)
def offline_test_guard(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Block outbound IPv4/IPv6/DNS and inherited real credentials for every test."""
    get_settings.cache_clear()
    suspicious = credential_names(os.environ)
    if suspicious:
        pytest.fail("Remove real credentials before tests: " + ", ".join(suspicious))
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex
    sendto, getaddrinfo = socket.socket.sendto, socket.getaddrinfo

    def guarded_connect(sock: Any, address: Any) -> Any:
        if sock.family in {socket.AF_INET, socket.AF_INET6}:
            check_host(address[0])
        return connect(sock, address)

    def guarded_connect_ex(sock: Any, address: Any) -> Any:
        if sock.family in {socket.AF_INET, socket.AF_INET6}:
            check_host(address[0])
        return connect_ex(sock, address)

    def guarded_sendto(sock: Any, *args: Any) -> Any:
        if sock.family in {socket.AF_INET, socket.AF_INET6}:
            check_host(args[-1][0])
        return sendto(sock, *args)

    def guarded_dns(host: Any, *args: Any, **kwargs: Any) -> Any:
        check_host(host)
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", guarded_sendto)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_dns)
    try:
        yield
    finally:
        get_settings.cache_clear()


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "benchmark: in-memory performance acceptance")
    config.addinivalue_line("markers", "demo: canonical synthetic Appendix demo acceptance")
    config.addinivalue_line("markers", "regression: evidence for a tracked defect")
    config.addinivalue_line("markers", "slow: repeated or larger offline validation")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        path = item.path.relative_to(ROOT)
        if path.as_posix() in {"test_smoke.py", "test_validate_traceability.py"}:
            continue
        if path.parts[0] == "performance":
            item.add_marker(pytest.mark.benchmark)
            continue
        if len(path.parts) < 2 or path.parts[0] not in {"unit", "integration", "e2e"}:
            raise pytest.UsageError(f"Unclassified test {path}: use unit, integration or e2e")
        item.add_marker(getattr(pytest.mark, path.parts[0]))


@pytest.fixture
def fixtures_dir() -> Path:
    return ROOT / "fixtures/youtube"


@pytest.fixture
def fixture_provider(fixtures_dir: Path) -> FixtureProvider:
    return FixtureProvider(fixtures_dir)


@pytest.fixture
def playlist_write_provider_factory() -> Any:
    """Construct A's real fault-injecting provider once its dependency is installed."""

    def make(*, faults: Any = ()) -> Any:
        from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider

        return FixtureWritePlaylistProvider(faults=faults)

    return make


@pytest.fixture
def proposal_flow(tmp_path: Path) -> Any:
    """Bind the real ProposalRepo, PlaylistProposalService, and MCP harness."""
    from tests.support.proposal_flow import ProposalFlowAdapter

    adapter = ProposalFlowAdapter(tmp_path)
    try:
        yield adapter
    finally:
        adapter.close()


@pytest.fixture
def account_provider_two_principals(
    fixtures_dir: Path, principal_a: Any, principal_b: Any
) -> FixtureAccountProvider:
    return FixtureAccountProvider(
        {principal_a.key: "set_a", principal_b.key: "set_b"},
        fixtures_dir=fixtures_dir.parent / "account",
    )


@pytest.fixture
def frozen_clock() -> FakeClock:
    return FakeClock(datetime(2026, 1, 1, tzinfo=UTC))


@pytest.fixture
def settings_factory() -> Any:
    from yt_intel.config import Settings

    def make(**overrides: Any) -> Settings:
        return Settings(**({"_env_file": None, "environment": "test"} | overrides))

    return make


@pytest.fixture(scope="session")
def issuer() -> FakeIssuer:
    return FakeIssuer()


@pytest.fixture
def principal_a(issuer: FakeIssuer) -> Any:
    from yt_intel.common import Principal

    return Principal(issuer.issuer, "user_alpha")


@pytest.fixture
def principal_b(issuer: FakeIssuer) -> Any:
    from yt_intel.common import Principal

    return Principal(issuer.issuer, "user_beta")


@pytest.fixture
def auth_headers_a(issuer: FakeIssuer) -> dict[str, str]:
    return {"Authorization": f"Bearer {issuer.mint('user_alpha')}"}


@pytest.fixture
def auth_headers_b(issuer: FakeIssuer) -> dict[str, str]:
    return {"Authorization": f"Bearer {issuer.mint('user_beta')}"}
