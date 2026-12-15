"""Tests for cross-source deduplication, legacy migration, and broker write services."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.finance_hub.const import CONF_CONNECTION_TYPE, DOMAIN
from custom_components.finance_hub.dedup import (
    deduplicate_cash_accounts,
    deduplicate_positions,
    normalize_institution_slug,
)
from custom_components.finance_hub.providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_TRADING212,
)
from custom_components.finance_hub.providers.alpaca import AlpacaClient
from custom_components.finance_hub.providers.migration import (
    async_migrate_legacy_integrations,
)
from custom_components.finance_hub.providers.trading212 import Trading212Client


def test_dedup_institution_slugs() -> None:
    assert normalize_institution_slug("Trade Republic Bank GmbH") == "traderepublic"
    assert normalize_institution_slug("ING-DiBa AG") == "ing"
    assert normalize_institution_slug("Trading 212 UK Ltd") == "trading212"
    assert normalize_institution_slug("Deutsche Kreditbank (DKB)") == "dkb"


def test_dedup_cash_tr_native_wins_and_fallback_when_offline() -> None:
    accounts = [
        {
            "name": "TR Cash",
            "broker": "Trade Republic",
            "provider": "native_traderepublic",
            "category": "checking",
            "balance": 7601.59,
            "online": True,
        },
        {
            "name": "TR PSD2",
            "broker": "Trade Republic (PSD2)",
            "provider": "enable_banking",
            "category": "checking",
            "balance": 7600.00,
            "iban": "DE88100110012620000000",
            "online": True,
        },
        {
            "name": "TR Finanzfluss",
            "broker": "Trade Republic",
            "provider": "native_finanzfluss",
            "category": "checking",
            "balance": 7590.00,
            "online": True,
        },
        {
            "name": "DKB Giro",
            "broker": "DKB",
            "provider": "native_finanzfluss",
            "category": "checking",
            "balance": 2100.00,
            "online": True,
        },
    ]
    merged, labels = deduplicate_cash_accounts(accounts)
    assert len(merged) == 2
    assert len(labels) == 2
    tr = next(a for a in merged if a["provider"] == "native_traderepublic")
    assert tr["balance"] == 7601.59
    assert tr["iban"] == "DE88100110012620000000"
    assert any(a["broker"] == "DKB" and a["balance"] == 2100.00 for a in merged)

    # Offline primary -> healthy PSD2 takes precedence
    accounts[0]["online"] = False
    merged_offline, _ = deduplicate_cash_accounts(accounts)
    tr_fb = next(a for a in merged_offline if "Trade Republic" in a["broker"])
    assert tr_fb["provider"] == "enable_banking"
    assert tr_fb["balance"] == 7600.00


def test_dedup_iban_and_positions() -> None:
    cash = [
        {
            "name": "ING Giro",
            "broker": "ING-DiBa",
            "provider": "fints",
            "iban": "DE12 5001 0517 0648 4898 90",
            "balance": 3500.0,
            "online": True,
        },
        {
            "name": "ING Extra",
            "broker": "ING",
            "provider": "native_finanzfluss",
            "iban": "DE12500105170648489890",
            "balance": 3499.0,
            "online": True,
        },
    ]
    merged_cash, labels = deduplicate_cash_accounts(cash)
    assert len(merged_cash) == 1
    assert merged_cash[0]["provider"] == "fints"
    assert len(labels) == 1

    positions = [
        {
            "broker": "Trading 212",
            "provider": "native_trading212",
            "ticker": "VWCE",
            "value": 5000.0,
            "online": True,
        },
        {
            "broker": "Trading212",
            "provider": "native_finanzfluss",
            "ticker": "VWCE",
            "isin": "IE00BK5BQT80",
            "value": 4980.0,
            "online": True,
        },
    ]
    merged_pos = deduplicate_positions(positions)
    assert len(merged_pos) == 1
    assert merged_pos[0]["value"] == 5000.0
    assert merged_pos[0]["isin"] == "IE00BK5BQT80"


async def test_migrate_legacy_integrations_all_domains() -> None:
    hass = MagicMock()
    hass.data = {}
    hass.config_entries = MagicMock()
    hass.config_entries.flow = MagicMock()
    hass.config_entries.flow.async_init = AsyncMock()
    hass.config_entries.async_set_disabled_by = AsyncMock()
    hass.config_entries.async_remove = AsyncMock()

    def _entry(
        eid: str,
        title: str,
        data: dict,
        options: dict | None = None,
        disabled: str | None = None,
    ):
        e = MagicMock()
        e.entry_id = eid
        e.title = title
        e.data = data
        e.options = options or {}
        e.disabled_by = disabled
        return e

    by_domain = {
        "fints": [_entry("e1", "ING", {"blz": "50010517", "username": "u1"})],
        "traderepublic": [
            _entry("e2", "TR Old", {"phone_number": "+49123"}, disabled="user")
        ],
        "trading212": [_entry("e3", "T212", {"api_key": "k1", "environment": "live"})],
        "alpaca_markets": [
            _entry(
                "e4", "Alpaca", {"api_key": "ak", "api_secret": "as", "mode": "paper"}
            )
        ],
        "finanzfluss": [_entry("e5", "FF", {"email": "a@b.de", "access_token": "tok"})],
        DOMAIN: [],
    }
    hass.config_entries.async_entries = MagicMock(
        side_effect=lambda d: by_domain.get(d, [])
    )

    with patch(
        "custom_components.finance_hub.providers.migration.storage.Store"
    ) as mock_store_cls:
        store = MagicMock()
        store.async_load = AsyncMock(return_value={})
        store.async_save = AsyncMock()
        mock_store_cls.return_value = store

        migrated = await async_migrate_legacy_integrations(hass)

    assert migrated == 4
    assert hass.config_entries.flow.async_init.await_count == 4
    assert hass.config_entries.async_remove.await_count >= 4

    calls = [
        c.kwargs["data"] for c in hass.config_entries.flow.async_init.call_args_list
    ]
    assert calls[0].get(CONF_CONNECTION_TYPE, "fints") == "fints"
    assert calls[1][CONF_CONNECTION_TYPE] == CONNECTION_TYPE_TRADING212
    assert calls[2][CONF_CONNECTION_TYPE] == CONNECTION_TYPE_ALPACA
    assert calls[3][CONF_CONNECTION_TYPE] == CONNECTION_TYPE_FINANZFLUSS


async def test_alpaca_write_guards_and_t212_cancel() -> None:
    session = MagicMock()
    live_client = AlpacaClient(session, "k", "s", mode="live")
    live_client._request = AsyncMock(return_value={"id": "ord-1"})  # type: ignore[method-assign]

    with pytest.raises(HomeAssistantError):
        await live_client.place_order({"symbol": "AAPL", "qty": 1, "side": "buy"})
    with pytest.raises(HomeAssistantError):
        await live_client.cancel_order("ord-1")
    with pytest.raises(HomeAssistantError):
        await live_client.close_position("AAPL")

    await live_client.place_order(
        {"symbol": "AAPL", "qty": 1, "side": "buy"}, confirm_live=True
    )
    live_client._request.assert_awaited_once()

    paper_client = AlpacaClient(session, "k", "s", mode="paper")
    paper_client._request = AsyncMock(return_value={"id": "ord-2"})  # type: ignore[method-assign]
    res = await paper_client.place_order({"symbol": "MSFT", "qty": 2, "side": "buy"})
    assert res["id"] == "ord-2"
    await paper_client.cancel_order("ord-2")
    await paper_client.close_position("MSFT", percentage=50.0)

    t212 = Trading212Client(session, "t212k", "t212s", env="demo")
    t212._request = AsyncMock(side_effect=[[{"id": 11}, {"id": 22}], None, None])  # type: ignore[method-assign]
    cancelled = await t212.cancel_all_orders()
    assert cancelled == 2
