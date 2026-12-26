"""Regression tests for auth repair deduplication, TR keeper 401, and diagnostics."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import ConfigEntryAuthFailed

from custom_components.finance_hub import diagnostics
from custom_components.finance_hub.const import DOMAIN
from custom_components.finance_hub.coordinator import FinTSDataUpdateCoordinator
from custom_components.finance_hub.traderepublic_keeper import TradeRepublicWSKeeper


@pytest.mark.asyncio
async def test_fints_coordinator_clears_stale_repair_on_auth_failed() -> None:
    """ConfigEntryAuthFailed clears custom repair so HA native reauth is not duplicated."""
    coord = object.__new__(FinTSDataUpdateCoordinator)
    coord.hass = MagicMock()
    coord.entry = MagicMock(entry_id="fints_e1", title="Test Bank")
    coord._delta_meta = {"initial_full_sync_done": True, "last_tx_date": "2026-12-01"}
    coord._force_full_sync = False
    coord._configured_tx_days = 30
    coord.client = MagicMock()
    coord.client.async_fetch_all_data = AsyncMock(
        side_effect=ConfigEntryAuthFailed("bad pin")
    )
    coord._create_auth_repair_issue = MagicMock()  # type: ignore[method-assign]
    coord._clear_auth_repair_issue = MagicMock()  # type: ignore[method-assign]

    with pytest.raises(ConfigEntryAuthFailed):
        await coord._async_update_data()

    coord._create_auth_repair_issue.assert_not_called()
    coord._clear_auth_repair_issue.assert_called_once()


def test_keeper_notify_reauth_once_and_reset() -> None:
    """Keeper deletes stale custom repair and triggers native reauth once per auth failure."""
    hass = MagicMock()
    entry = MagicMock(entry_id="tr_e1")
    entry.async_start_reauth = MagicMock()
    keeper = TradeRepublicWSKeeper(
        hass=hass,
        phone_number="+491700000000",
        pin="1234",
        session_token="expired",
        entry=entry,
        ws_keepalive=False,
    )

    with patch("homeassistant.helpers.issue_registry.async_delete_issue") as del_issue:
        keeper._notify_reauth_once()
        keeper._notify_reauth_once()

    del_issue.assert_called_once_with(hass, DOMAIN, "auth_renewal_required_tr_e1")
    entry.async_start_reauth.assert_called_once_with(hass)

    keeper.clear_auth_rejected()
    with patch("homeassistant.helpers.issue_registry.async_delete_issue") as del_issue2:
        keeper._notify_reauth_once()
    del_issue2.assert_called_once_with(hass, DOMAIN, "auth_renewal_required_tr_e1")
    assert entry.async_start_reauth.call_count == 2


@pytest.mark.asyncio
async def test_diagnostics_falls_back_to_last_success(caplog) -> None:
    """Diagnostics works for coordinators exposing _last_success instead of last_update."""
    ts = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    coord = MagicMock(spec=["data", "_last_success", "last_update_success"])
    coord.data = {"pin": "secret", "net_value": 42.0}
    coord._last_success = ts
    coord.last_update_success = True

    entry = MagicMock(entry_id="tr_diag", data={}, options={})
    hass = MagicMock()
    hass.data = {DOMAIN: {"tr_diag": coord}}

    with caplog.at_level(logging.WARNING):
        result = await diagnostics.async_get_config_entry_diagnostics(hass, entry)

    assert result["last_update"] == ts.isoformat()
    assert result["last_update_success"] is True
    assert result["coordinator_data"]["pin"] != "secret"


@pytest.mark.asyncio
async def test_reconfigure_fints_keeps_existing_pin_and_clears_repairs() -> None:
    """Reconfigure keeps stored PIN when blank, validates HTTPS, and clears stale repairs."""
    from custom_components.finance_hub.config_flow_fints import (
        FinTSReconfigureFlowMixin,
    )
    from custom_components.finance_hub.const import (
        CONF_BANK_CODE,
        CONF_CONNECTION_TYPE,
        CONF_LOGIN,
        CONF_PIN,
        CONF_PRODUCT_ID,
        CONF_SERVER,
        CONNECTION_TYPE_FINTS,
    )

    entry = MagicMock()
    entry.entry_id = "rc_1"
    entry.data = {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_FINTS,
        CONF_BANK_CODE: "50010517",
        CONF_LOGIN: "user1",
        CONF_PIN: "oldpin",
        CONF_SERVER: "https://fints.example/hbci",
        CONF_PRODUCT_ID: "PROD1",
    }

    flow = FinTSReconfigureFlowMixin()
    flow.hass = MagicMock()
    flow.hass.config_entries.async_update_entry = MagicMock()
    flow.hass.config_entries.async_reload = AsyncMock()
    flow._get_reconfigure_entry = MagicMock(return_value=entry)  # type: ignore[method-assign]
    flow.async_show_form = MagicMock(side_effect=lambda **kw: {"type": "form", **kw})  # type: ignore[method-assign]
    flow.async_abort = MagicMock(side_effect=lambda **kw: {"type": "abort", **kw})  # type: ignore[method-assign]

    bad = await flow.async_step_reconfigure({CONF_SERVER: "http://insecure.example"})
    assert bad["errors"][CONF_SERVER] == "invalid_server_url"

    fake_client = MagicMock(async_connect_and_test=AsyncMock())
    with (
        patch(
            "custom_components.finance_hub.config_flow_fints.FinTSClient",
            return_value=fake_client,
        ),
        patch(
            "custom_components.finance_hub.config_flow_fints.ir.async_delete_issue"
        ) as del_issue,
    ):
        res = await flow.async_step_reconfigure(
            {
                CONF_BANK_CODE: "50010517",
                CONF_LOGIN: "user1",
                CONF_PIN: "",
                CONF_SERVER: "https://fints.example/hbci",
            }
        )

    assert res["reason"] == "reconfigure_successful"
    updated = flow.hass.config_entries.async_update_entry.call_args.kwargs["data"]
    assert updated[CONF_PIN] == "oldpin"
    del_issue.assert_called_once_with(flow.hass, DOMAIN, "auth_renewal_required_rc_1")
    flow.hass.config_entries.async_reload.assert_awaited_once_with("rc_1")
