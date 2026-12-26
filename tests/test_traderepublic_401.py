"""Tests for clean Trade Republic HTTP 401 session expiration handling."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import ConfigEntryAuthFailed

from custom_components.finance_hub.const import (
    CONF_PIN,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_SESSION_TOKEN,
)
from custom_components.finance_hub.traderepublic_api import InvalidAuthError
from custom_components.finance_hub.traderepublic_coordinator import (
    TradeRepublicNativeCoordinator,
)


def _make_entry(options: dict | None = None) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "tr_401_test"
    entry.title = "Trade Republic"
    entry.data = {
        CONF_TR_PHONE_NUMBER: "+491701234567",
        CONF_PIN: "1234",
        CONF_TR_SESSION_TOKEN: "expired_jwt",
    }
    entry.options = options if options is not None else {}
    entry.async_start_reauth = MagicMock()
    return entry


def _make_coord(
    hass: MagicMock, entry: MagicMock, data: dict | None
) -> TradeRepublicNativeCoordinator:
    """Build a coordinator without depending on MockDataUpdateCoordinator kwargs."""
    coord = object.__new__(TradeRepublicNativeCoordinator)
    coord.hass = hass
    coord.config_entry = entry
    coord.phone_number = "+491701234567"
    coord.data = data
    coord._backoff_until = None
    coord._consecutive_failures = 0
    coord._last_success = None
    coord._force_update = False
    coord._has_fetched_live = False
    coord._reauth_notified = False
    coord._failed_token = None
    coord.store = MagicMock()
    coord.store.async_save = AsyncMock()
    coord._try_psd2_fallback = MagicMock(return_value=None)  # type: ignore[method-assign]
    coord._create_tr_reauth_repair_issue = MagicMock()  # type: ignore[method-assign]
    coord._clear_tr_reauth_repair_issue = MagicMock()  # type: ignore[method-assign]
    return coord


@pytest.mark.asyncio
async def test_tr_coordinator_pauses_retries_after_401_with_cache(caplog) -> None:
    """Expired token logs WARNING once, marks keeper rejected, clears stale repair, and returns stale cache."""
    hass = MagicMock()
    keeper = MagicMock()
    keeper.session_token = "expired_jwt"
    keeper.refresh_token = ""
    keeper._auth_rejected = False
    hass.data = {"finance_hub": {"tr_401_test_tr_keeper": keeper}}
    entry = _make_entry({"keep_cached_on_unavailable": True})

    coord = _make_coord(hass, entry, {"net_value": 100.0})

    fake_client = MagicMock()
    fake_client.connect = AsyncMock(side_effect=InvalidAuthError("HTTP 401"))
    fake_client.close = AsyncMock()

    with (
        patch(
            "custom_components.finance_hub.traderepublic_coordinator.TradeRepublicAPIClient",
            return_value=fake_client,
        ),
        caplog.at_level(logging.WARNING),
    ):
        r1 = await coord._async_update_data()
        r2 = await coord._async_update_data()

    assert r1["stale"] is True
    assert r2["stale"] is True
    assert keeper._auth_rejected is True
    assert fake_client.connect.await_count == 1
    entry.async_start_reauth.assert_called_once()
    coord._create_tr_reauth_repair_issue.assert_not_called()
    coord._clear_tr_reauth_repair_issue.assert_called_once()
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1


@pytest.mark.asyncio
async def test_tr_coordinator_raises_auth_failed_without_cache() -> None:
    """Without cached data, expired token raises ConfigEntryAuthFailed and pauses retries."""
    hass = MagicMock()
    hass.data = {}
    entry = _make_entry({"keep_cached_on_unavailable": True})

    coord = _make_coord(hass, entry, None)

    fake_client = MagicMock()
    fake_client.connect = AsyncMock(side_effect=InvalidAuthError("HTTP 401"))
    fake_client.close = AsyncMock()

    with patch(
        "custom_components.finance_hub.traderepublic_coordinator.TradeRepublicAPIClient",
        return_value=fake_client,
    ):
        with pytest.raises(ConfigEntryAuthFailed):
            await coord._async_update_data()
        # Second poll with same failed token must not reconnect
        with pytest.raises(ConfigEntryAuthFailed):
            await coord._async_update_data()

    assert fake_client.connect.await_count == 1
