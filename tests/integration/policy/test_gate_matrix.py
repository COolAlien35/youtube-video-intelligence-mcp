"""Policy-decision and live-constructor matrix; no live API calls."""

from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine

from yt_intel.common.errors import AppError
from yt_intel.config import Settings
from yt_intel.policy.gates import Capability, PolicyGates
from yt_intel.policy.ledger import ComplianceLedger, GateId
from yt_intel.provider.account_live import LiveAccountProvider
from yt_intel.provider.factory import build_provider
from yt_intel.provider.write_live import LivePlaylistWriteProvider

pytestmark = pytest.mark.security
MAPPING = {
    Capability.DERIVED: {1, 2, 3, 7, 8},
    Capability.ACCOUNT: {4, 5, 7, 8},
    Capability.CROSS_OWNER: {6, 7, 8},
    Capability.PRESENTATION: {7, 8},
    Capability.PLAYLIST_WRITE: {4, 5, 7, 8},
}


@pytest.mark.parametrize("gate", list(GateId))
@pytest.mark.parametrize(
    "flag,evidence",
    [(False, "POL-126"), (True, None), (True, ""), ("true", "POL-126"), (True, "../untrusted")],
)
def test_missing_evidence_or_malformed_flags_stay_closed(gate, flag, evidence):
    engine = create_engine("sqlite://")
    try:
        flags = {f"{gate.name.lower()}_open": flag, f"{gate.name.lower()}_evidence": evidence}
        gates = PolicyGates(SimpleNamespace(**flags), ComplianceLedger(engine))
        assert not gates.is_open(gate)
    finally:
        engine.dispose()


@pytest.mark.parametrize("capability", list(Capability))
def test_only_mapped_capabilities_unlock_and_each_required_gate_is_necessary(capability):
    engine = create_engine("sqlite://")
    try:
        flags = {}
        gates = PolicyGates(SimpleNamespace(), ComplianceLedger(engine))
        assert not gates.live_youtube_allowed(capability)
        for number in MAPPING[capability]:
            flags[f"pol_{number:02}_open"] = True
            flags[f"pol_{number:02}_evidence"] = "POL-126"
        gates = PolicyGates(SimpleNamespace(**flags), gates.ledger)
        for other in Capability:
            assert gates.live_youtube_allowed(other) == (MAPPING[other] <= MAPPING[capability])
        for number in MAPPING[capability]:
            setattr(gates.settings, f"pol_{number:02}_open", False)
            assert not gates.live_youtube_allowed(capability)
            setattr(gates.settings, f"pol_{number:02}_open", True)
    finally:
        engine.dispose()


def test_default_live_factories_refuse_and_fixture_path_is_unaffected(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path)
    assert build_provider(settings).calls == {}
    with pytest.raises(AppError):
        build_provider(settings.model_copy(update={"live_youtube_enabled": True}))
    with pytest.raises(AppError):
        LiveAccountProvider(settings, object())
    with pytest.raises(AppError):
        LivePlaylistWriteProvider(object(), settings)


@pytest.mark.parametrize("provider_type", ["account", "write"])
@pytest.mark.regression
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="#141: live constructors currently bypass written-evidence gates",
)
async def test_live_constructors_require_written_evidence_not_just_true_flags(
    tmp_path, provider_type
):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        live_youtube_enabled=True,
        playlist_writes_enabled=True,
        pol_04_open=True,
        pol_05_open=True,
        pol_08_open=True,
    )
    refused = False
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(500))
    ) as client:
        try:
            if provider_type == "account":
                LiveAccountProvider(settings, object(), http_client=client)
            else:
                LivePlaylistWriteProvider(object(), settings)
        except AppError:
            refused = True
    assert refused, "Flags with no evidence must not construct a live provider"
