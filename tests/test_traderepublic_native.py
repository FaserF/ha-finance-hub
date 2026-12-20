"""Tests for unified native Trade Republic support inside ha-fints."""

from __future__ import annotations

import base64
import json
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub import async_update_listener
from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_PIN,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_TR_NATIVE,
)
from custom_components.finance_hub.traderepublic_flow import TradeRepublicFlowMixin
from custom_components.finance_hub.traderepublic_keeper import TradeRepublicWSKeeper
from custom_components.finance_hub.traderepublic_migration import (
    async_migrate_legacy_traderepublic,
)


class _DummyFlow(TradeRepublicFlowMixin):
    def __init__(self, hass, reauth_entry=None) -> None:
        self.hass = hass
        self._reauth_entry = reauth_entry
        self._tr_phone = ""
        self._tr_pin = ""
        self._tr_process_id = None
        self._tr_required_action = "DEVICE_CONFIRMATION"
        self._unique_id = None

    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}

    def async_abort(self, **kwargs):
        return {"type": "abort", **kwargs}

    async def async_set_unique_id(self, unique_id: str | None = None):
        self._unique_id = unique_id

    def _abort_if_unique_id_configured(self, **kwargs):
        return None

    async def async_step_eb_credentials(self, user_input=None):
        return {"type": "form", "step_id": "eb_credentials"}


def _make_hass() -> MagicMock:
    hass = MagicMock()
    hass.data = {}
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[])
    hass.config_entries.flow = MagicMock()
    hass.config_entries.flow.async_init = AsyncMock()
    hass.config_entries.async_set_disabled_by = AsyncMock()
    hass.config_entries.async_update_entry = MagicMock(
        side_effect=lambda entry, data: setattr(entry, "data", data)
    )
    hass.config_entries.async_reload = AsyncMock()
    return hass


@pytest.mark.asyncio
async def test_migrate_legacy_traderepublic_entry() -> None:
    """Active standalone traderepublic entry is imported into fints and disabled."""
    hass = _make_hass()
    old_entry = MagicMock()
    old_entry.domain = "traderepublic"
    old_entry.entry_id = "tr_legacy_1"
    old_entry.disabled_by = None
    old_entry.data = {
        "phone_number": "+491701234567",
        "pin": "1234",
        "session_token": "sess_old",
        "refresh_token": "ref_old",
    }
    old_entry.options = {}
    hass.config_entries.async_entries.side_effect = lambda dom: (
        [old_entry] if dom == "traderepublic" else []
    )

    mock_store = MagicMock()
    mock_store.async_load = AsyncMock(return_value=None)
    with (
        patch(
            "custom_components.finance_hub.traderepublic_migration.storage.Store",
            return_value=mock_store,
        ),
        patch(
            "custom_components.finance_hub.traderepublic_migration.ir.async_create_issue"
        ) as mock_issue,
    ):
        count = await async_migrate_legacy_traderepublic(hass)

    assert count == 1
    init_data = hass.config_entries.flow.async_init.call_args.kwargs["data"]
    assert init_data[CONF_CONNECTION_TYPE] == CONNECTION_TYPE_TR_NATIVE
    assert init_data[CONF_TR_PHONE_NUMBER] == "+491701234567"
    assert init_data[CONF_TR_REFRESH_TOKEN] == "ref_old"
    hass.config_entries.async_set_disabled_by.assert_awaited_once()
    mock_issue.assert_called_once()


@pytest.mark.asyncio
async def test_ws_keeper_rotation_and_skip_reload() -> None:
    """WSKeeper rotates tokens, saves to Store, and suppresses HA reload."""
    hass = _make_hass()
    payload = (
        base64.urlsafe_b64encode(json.dumps({"exp": 100}).encode()).decode().rstrip("=")
    )
    entry = MagicMock()
    entry.entry_id = "fints_tr_1"
    entry.data = {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE,
        CONF_TR_PHONE_NUMBER: "+491701234567",
        CONF_TR_SESSION_TOKEN: f"h.{payload}.s",
        CONF_TR_REFRESH_TOKEN: "ref_1",
    }
    mock_store = MagicMock()
    mock_store.async_save = AsyncMock()
    with patch(
        "custom_components.finance_hub.mariadb_kv.Store",
        return_value=mock_store,
    ):
        keeper = TradeRepublicWSKeeper(
            hass,
            "+491701234567",
            "1234",
            f"h.{payload}.s",
            entry=entry,
            refresh_token="ref_1",
        )
    with patch(
        "custom_components.finance_hub.traderepublic_keeper.async_refresh_session",
        AsyncMock(return_value={"session_token": "sess_2", "refresh_token": "ref_2"}),
    ):
        ok = await keeper.async_rotate_now()

    assert ok is True
    assert entry.data[CONF_TR_SESSION_TOKEN] == "sess_2"
    assert entry.data[CONF_TR_REFRESH_TOKEN] == "ref_2"
    mock_store.async_save.assert_awaited()

    await async_update_listener(hass, entry)
    hass.config_entries.async_reload.assert_not_awaited()


@pytest.mark.asyncio
async def test_tr_native_flow_push_reauth() -> None:
    """Native TR reauth renders tr_mfa_push and persists refresh_token with empty code."""
    hass = _make_hass()
    entry = MagicMock()
    entry.entry_id = "fints_tr_1"
    entry.data = {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE,
        CONF_TR_PHONE_NUMBER: "+491701234567",
        CONF_PIN: "1234",
    }
    flow = _DummyFlow(hass, reauth_entry=entry)

    with (
        patch.dict(sys.modules, {"homeassistant.helpers.aiohttp_client": MagicMock()}),
        patch(
            "custom_components.finance_hub.traderepublic_flow.create_tr_http_session",
            return_value=MagicMock(
                __aenter__=AsyncMock(return_value=MagicMock()),
                __aexit__=AsyncMock(return_value=None),
            ),
        ),
        patch(
            "custom_components.finance_hub.traderepublic_flow.async_web_login_init",
            AsyncMock(
                return_value={
                    "processId": "proc_1",
                    "requiredAction": "DEVICE_CONFIRMATION",
                }
            ),
        ),
        patch(
            "custom_components.finance_hub.traderepublic_flow.async_web_login_verify",
            AsyncMock(
                return_value={
                    "session_token": "sess_new",
                    "refresh_token": "ref_new",
                }
            ),
        ),
    ):
        res_mfa = await flow.async_step_reauth_confirm_tr_native(
            {CONF_TR_PHONE_NUMBER: "+491701234567", CONF_PIN: "1234"}
        )
        assert res_mfa["step_id"] == "tr_mfa_push"
        res_done = await flow.async_step_tr_mfa_push({"code": ""})
        assert res_done["type"] == "abort"
        assert res_done["reason"] == "reauth_successful"
        assert entry.data[CONF_TR_SESSION_TOKEN] == "sess_new"
        assert entry.data[CONF_TR_REFRESH_TOKEN] == "ref_new"
