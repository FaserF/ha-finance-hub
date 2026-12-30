"""Regression tests for Trade Republic timeout/PII, FinTS delta guard, T212, cash totals, temp holds, paperless & snapshots."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp

from custom_components.finance_hub.analytics import compute_cashflow_analytics
from custom_components.finance_hub.analytics_rules import (
    is_zero_temp_hold,
    pick_last_transaction,
)
from custom_components.finance_hub.const import DEFAULT_FETCH_TRANSACTIONS
from custom_components.finance_hub.coordinator import FinTSDataUpdateCoordinator
from custom_components.finance_hub.history_store import FinTSHistoryStore
from custom_components.finance_hub.paperless_reconcile import (
    reconcile_invoices_with_history,
)
from custom_components.finance_hub.portfolio import compute_portfolio_analytics
from custom_components.finance_hub.providers.trading212 import (
    Trading212AuthError,
    Trading212Client,
    Trading212Coordinator,
)
from custom_components.finance_hub.sensor_extra import TradeRepublicNativeSensor
from custom_components.finance_hub.traderepublic_addon import TradeRepublicAddonClient
from custom_components.finance_hub.traderepublic_flow_helpers import (
    map_tr_addon_login_error,
)


def test_default_fetch_transactions_is_enabled() -> None:
    """FinTS transaction fetching must default to True globally."""
    assert DEFAULT_FETCH_TRANSACTIONS is True


def test_tr_addon_timeout_maps_to_distinct_error() -> None:
    """TimeoutError returns HTTP 504 addon_login_timeout, not cannot_connect_addon."""
    assert map_tr_addon_login_error(504, {"error": "addon_login_timeout"}) == "addon_login_timeout"
    assert map_tr_addon_login_error(200, {"error": "addon_login_timeout"}) == "addon_login_timeout"
    assert map_tr_addon_login_error(0, None) == "cannot_connect_addon"

    async def _run() -> None:
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.post = MagicMock(side_effect=TimeoutError("timed out"))
        client = TradeRepublicAddonClient(
            addon_url="http://605cee21-traderepublic:8095",
            session=mock_session,
        )
        status, body = await client.async_init_login_status(
            "http://605cee21-traderepublic:8095", "+491701234567", "1234"
        )
        assert status == 504
        assert body == {"error": "addon_login_timeout"}

    asyncio.run(_run())


def test_tr_native_sensor_masks_phone_in_device_info() -> None:
    """TradeRepublicNativeSensor device name must mask E.164 phone numbers."""
    coord = MagicMock()
    coord.data = {"net_value": 123.45}
    entry = MagicMock()
    entry.entry_id = "tr_entry_1"
    entry.data = {"phone_number": "+491701234567"}

    sensor = TradeRepublicNativeSensor(
        coord, entry, "2.2.8", ("net_value", "Total Account Value", "mdi:cash", "EUR", None)
    )
    info = sensor.device_info
    assert info is not None
    name = str(info.get("name") or "")
    assert "+491701234567" not in name
    assert "•••4567" in name


def test_fints_delta_cursor_not_poisoned_when_fetch_disabled() -> None:
    """When fetch_transactions=False, delta cursor must NOT advance or mark full sync done."""

    async def _run() -> None:
        entry = MagicMock()
        entry.entry_id = "ing_entry"
        entry.title = "ING"
        entry.data = {
            "connection_type": "fints",
            "bank_code": "50010517",
            "login": "user",
            "pin": "1234",
            "server": "https://fints.ing.de/fints/",
        }
        entry.options = {"fetch_transactions": False, "transaction_days": 90}
        hass = MagicMock()
        hass.data = {}
        hass.async_create_task = MagicMock()
        coord = FinTSDataUpdateCoordinator(hass, entry)
        coord._delta_store = MagicMock()
        coord._delta_store.async_load = AsyncMock(return_value={})
        coord._delta_store.async_save = AsyncMock()
        coord.client.fetch_transactions = False
        with patch.object(
            coord.client,
            "async_fetch_all_data",
            AsyncMock(
                return_value={"accounts": {"DE123": {"balance": 100.0, "transactions": []}}, "tan_required": False}
            ),
        ):
            await coord._async_update_data()
        coord._delta_store.async_save.assert_not_awaited()
        assert coord._delta_meta == {}

    asyncio.run(_run())


def test_trading212_caches_info_and_handles_optional_401() -> None:
    """Trading212Client caches account/info for 24h and ignores 401 on optional endpoints."""

    async def _run() -> None:
        session = MagicMock(spec=aiohttp.ClientSession)
        client = Trading212Client(session, "key", "secret", env="live")
        calls: list[str] = []

        async def _fake_req(method: str, path: str, *, json_body: dict[str, object] | None = None) -> object:
            calls.append(path)
            if path == "/api/v0/equity/account/cash":
                return {"free": 10.0, "invested": 5.0, "ppl": 1.0, "total": 16.0}
            if path == "/api/v0/equity/portfolio":
                return []
            if path == "/api/v0/equity/pies":
                raise Trading212AuthError("401 on optional")
            if path == "/api/v0/equity/orders":
                return []
            if path == "/api/v0/equity/account/info":
                return {"currencyCode": "EUR"}
            return {}

        with patch.object(client, "_request", side_effect=_fake_req):
            d1 = await client.fetch_all()
            d2 = await client.fetch_all()

        assert d1["total_value"] == 16.0
        assert d2["pies"] == []
        assert calls.count("/api/v0/equity/account/info") == 1
        assert calls.count("/api/v0/equity/orders") == 1

    asyncio.run(_run())


def test_trading212_coordinator_default_300s_and_dedups_401_warning() -> None:
    """Trading212Coordinator defaults to 300s and logs HTTP 401 warning once per outage."""

    async def _run() -> None:
        entry = MagicMock()
        entry.entry_id = "t212_1"
        entry.title = "Trading 212"
        entry.data = {"api_key": "k", "api_secret": "s", "environment": "live"}
        entry.options = {"keep_cached_on_unavailable": True}
        entry.async_start_reauth = MagicMock()
        hass = MagicMock()
        captured_kwargs: dict[str, object] = {}

        def _fake_super_init(self: object, _hass: object, _logger: object, **kwargs: object) -> None:
            captured_kwargs.update(kwargs)

        with (
            patch("custom_components.finance_hub.providers.trading212.async_get_clientsession"),
            patch(
                "custom_components.finance_hub.providers.trading212.DataUpdateCoordinator.__init__",
                _fake_super_init,
            ),
        ):
            coord = Trading212Coordinator(hass, entry)
        from datetime import timedelta

        interval = captured_kwargs.get("update_interval")
        assert isinstance(interval, timedelta) and interval.total_seconds() == 300
        coord.hass = hass
        coord.data = {"total_value": 58.13, "stale": False}
        with patch.object(coord.client, "fetch_all", AsyncMock(side_effect=Trading212AuthError("401"))):
            r1 = await coord._async_update_data()
            r2 = await coord._async_update_data()
        assert r1["stale"] is True and r2["stale"] is True
        assert entry.async_start_reauth.call_count == 1

    asyncio.run(_run())


def test_portfolio_cash_categories_sum_to_total_cash() -> None:
    """All 6 cash category totals (including bargeld and receivable) must sum to total_cash."""
    manual = {
        "cash1": {"id": "cash1", "name": "Bargeld", "balance": 500.0, "type": "bargeld"},
        "loan1": {"id": "loan1", "name": "Privates Darlehen", "balance": 3000.0, "type": "receivable"},
        "giro1": {"id": "giro1", "name": "Girokonto", "balance": 1000.0, "type": "girokonto"},
    }
    res = compute_portfolio_analytics(
        fints_accounts={},
        fints_holdings_accounts={},
        external_data={},
        manual_accounts=manual,
    )
    cat_sum = (
        res["girokonto_total"]
        + res["tagesgeld_total"]
        + res["festgeld_total"]
        + res["verrechnungskonto_total"]
        + res["bargeld_total"]
        + res["receivable_total"]
    )
    assert res["bargeld_total"] == 500.0
    assert res["receivable_total"] == 3000.0
    assert round(cat_sum, 2) == res["total_cash"]


def test_zero_temp_holds_filtered_from_last_and_recent_transactions() -> None:
    """0.00 EUR temporary holds must be skipped when selecting last/recent transactions."""
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    hold = {"id": "h1", "date": today, "amount": 0.0, "applicant_name": "Google *temporary Hold", "purpose": "Google *temporary Hold"}
    real = {"id": "r1", "date": today, "amount": -14.23, "applicant_name": "Shop", "purpose": "Purchase"}
    assert is_zero_temp_hold(hold) is True
    assert is_zero_temp_hold(real) is False
    assert pick_last_transaction([hold, real]) == real
    analytics = compute_cashflow_analytics([hold, real], own_ibans=set())
    ids = [t["id"] for t in analytics["recent_transactions"]]
    assert "h1" not in ids and "r1" in ids


def test_paperless_reconcile_prunes_non_tx_pending_rows() -> None:
    """Existing paperless_pending rows matching _NON_TX_DOC_TYPES must be removed."""
    store = MagicMock()
    store.get_all_transactions.return_value = [
        {
            "id": "paperless_99",
            "account_id": "paperless:pending",
            "date": "2026-12-20",
            "amount": -123.45,
            "applicant_name": "Example Insurance",
            "purpose": "[Pending sepa_transfer] Finanzamtsbescheinigung 2024",
            "source": "paperless_pending",
        }
    ]
    store.remove_transactions.return_value = 1
    stats = reconcile_invoices_with_history([], store)
    store.remove_transactions.assert_called_once_with(["paperless_99"])
    assert stats["stale_removed"] == 1


def test_paperless_normalize_next_url_preserves_scheme_and_host() -> None:
    """Upgrades http->https pagination URLs on matching host and blocks cross-host URLs."""
    from custom_components.finance_hub.paperless_reconcile import _normalize_next_url

    base = "https://paperless.example.invalid"
    assert (
        _normalize_next_url(
            base,
            "http://paperless.example.invalid/api/documents/?page=2&page_size=100",
        )
        == "https://paperless.example.invalid/api/documents/?page=2&page_size=100"
    )
    assert (
        _normalize_next_url(base, "/api/documents/?page=3")
        == "https://paperless.example.invalid/api/documents/?page=3"
    )
    assert _normalize_next_url(base, "https://other.example.invalid/api/documents/") is None
    assert _normalize_next_url(base, None) is None


def test_history_store_live_snapshot_reconciles_depot_to_asset_classes() -> None:
    """record_daily_snapshot must reconcile inconsistent live total_depot to asset-class sum."""
    hass = MagicMock()
    hs = FinTSHistoryStore(hass, "hub_test")
    hs.record_daily_snapshot(
        {
            "net_worth": 115000.0,
            "total_cash": 10000.0,
            "total_depot": 105000.0,
            "etfs_total": 60000.0,
            "stocks_total": 20000.0,
            "crypto_total": 0.0,
            "etc_total": 20000.0,
            "source": "live",
        }
    )
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    snap = hs.data["snapshots"][today]
    assert snap["total_depot"] == 100000.0
    assert snap["net_worth"] == 110000.0
