"""Account metadata must not escape through diagnostic logging."""

import logging

import pytest
from tests.support.account_fixture_builder import INJECTION
from tests.support.account_mcp import PERIOD, ROOT, account_app

pytestmark = pytest.mark.security


async def test_account_flows_do_not_log_private_metadata(tmp_path, caplog):
    async with account_app(tmp_path, sets={"alpha": ROOT / "account/injection"}) as ctx:
        # Startup config replaces handlers; attach capture afterwards at DEBUG.
        logging.getLogger().addHandler(caplog.handler)
        with caplog.at_level(logging.DEBUG):
            await ctx.connect("alpha")
            for source, extra in (
                ("liked_videos", {}),
                ("subscriptions", {}),
                ("playlist_items", {"playlist_id": "PLSYN_injection_0"}),
            ):
                result = await ctx.call(
                    "alpha",
                    args={
                        "source": source,
                        "period": PERIOD,
                        **extra,
                    },
                )
                assert result["ok"], result
            await ctx.call("alpha", "disconnect_google", {"account_ref": "user_alpha"})
        # The in-process test client owns its request payload. It is not part of
        # the deployed server; include all server/dependency loggers at DEBUG.
        messages = "\n".join(
            record.name + ": " + record.getMessage()
            for record in caplog.records
            if not record.name.startswith("mcp.client")
        )
        for forbidden in ("A-ONLY", "B-ONLY", "UCSYN", "SYNV_", "PLSYN_", INJECTION):
            assert forbidden not in messages, forbidden
        assert not any("create" in method or "insert" in method for method in ctx.provider.calls)
