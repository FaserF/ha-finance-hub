"""Tests for Trade Republic stale cache fallback and cache cleanup on entry removal."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub import async_remove_entry
from custom_components.finance_hub.portfolio import compute_portfolio_analytics
from custom_components.finance_hub.traderepublic_coordinator import (
    TradeRepublicNativeCoordinator,
)


@pytest.mark.asyncio
async def test_tr_coordinator_keeps_cached_crypto_on_auth_error() -> None:
    """TradeRepublicNativeCoordinator returns cached data (stale=True) when keep_cached_on_unavailable=True."""
    hass = MagicMock()
    hass.data = {}
    entry = SimpleNamespace(
        entry_id="tr_1",
        title="TR",
        data={"phone_number": "+49176123456", "pin": "1234", "session_token": "tok"},
        options={"keep_cached_on_unavailable": True},
        async_start_reauth=MagicMock(),
    )
    coord = TradeRepublicNativeCoordinator.__new__(TradeRepublicNativeCoordinator)
    coord.hass = hass
    coord.config_entry = entry  # type: ignore[assignment]
    coord.phone_number = "+49176123456"
    coord._backoff_until = None
    coord._consecutive_failures = 0
    coord._last_success = None
    coord._force_update = True
    coord._has_fetched_live = False
    coord.store = MagicMock()
    coord.data = {
        "net_value": 10000.0,
        "holdings": [
            {"name": "Bitcoin", "market_value": 6800.0, "instrument_type": "crypto"}
        ],
    }

    with patch(
        "custom_components.finance_hub.traderepublic_coordinator.TradeRepublicAPIClient"
    ) as mock_cls:
        client = mock_cls.return_value
        client.connect = AsyncMock()
        client.verify_session = AsyncMock(return_value=False)
        client.close = AsyncMock()

        res = await coord._async_update_data()
        assert res["stale"] is True
        assert res["net_value"] == 10000.0
        assert res["holdings"][0]["market_value"] == 6800.0
        entry.async_start_reauth.assert_called_once_with(hass)


@pytest.mark.asyncio
async def test_async_remove_entry_cleans_caches_unless_configured_to_keep() -> None:
    """async_remove_entry deletes provider cache stores when keep_cache_on_remove=False."""
    hass = MagicMock()
    removed_keys: list[str] = []

    class _FakeStore:
        def __init__(self, _hass, _ver, key: str) -> None:
            self.key = key

        async def async_remove(self) -> None:
            removed_keys.append(self.key)

    entry_del = SimpleNamespace(
        entry_id="e_del",
        data={"phone_number": "+49176123"},
        options={"keep_cache_on_remove": False},
    )
    entry_keep = SimpleNamespace(
        entry_id="e_keep",
        data={"phone_number": "+49176123"},
        options={"keep_cache_on_remove": True},
    )

    with patch(
        "custom_components.finance_hub.mariadb_kv.Store", side_effect=_FakeStore
    ):
        await async_remove_entry(hass, entry_keep)  # type: ignore[arg-type]
        assert removed_keys == []

        await async_remove_entry(hass, entry_del)  # type: ignore[arg-type]
        assert "finance_hub_t212_cache_e_del" in removed_keys
        assert "finance_hub_alpaca_cache_e_del" in removed_keys
        assert "finance_hub_ff_cache_e_del" in removed_keys
        assert "finance_hub_tr_49176123" in removed_keys


def test_stale_tr_prefers_fresh_psd2_cash_while_keeping_cached_crypto() -> None:
    """When TR Native is stale, fresh PSD2 cash is preferred while cached TR crypto is kept."""
    res = compute_portfolio_analytics(
        fints_accounts={
            "tr_psd2": {
                "name": "Trade Republic (PSD2)",
                "bank_name": "Trade Republic",
                "iban": "DE89500105175407324931",
                "balance": 7601.59,
                "stale": False,
                "provider": "psd2",
            }
        },
        fints_holdings_accounts={},
        external_data={
            "brokers": {
                "trade_republic": {
                    "cash": 5000.0,
                    "depot_value": 6800.0,
                    "positions_count": 1,
                    "available": True,
                    "stale": True,
                }
            },
            "accounts": [
                {
                    "id": "tr_cash_1",
                    "name": "Trade Republic Cash",
                    "broker": "Trade Republic",
                    "iban": "DE89500105175407324931",
                    "type": "cash",
                    "provider": "native_traderepublic",
                    "online": False,
                    "stale": True,
                    "balance": 5000.0,
                    "currency": "EUR",
                }
            ],
            "positions": [
                {
                    "name": "Bitcoin",
                    "broker": "Trade Republic",
                    "market_value": 6800.0,
                    "instrument_type": "crypto",
                }
            ],
        },
        manual_accounts={},
    )
    assert res["total_cash"] == pytest.approx(7601.59)
    assert res["crypto_total"] == pytest.approx(6800.0)
    assert res["total_depot"] == pytest.approx(6800.0)
