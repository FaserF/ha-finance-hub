"""Tests for paper trading exclusion, cache eviction, and fast Settings loading."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_INFLATION_MODE,
    DOMAIN,
)
from custom_components.finance_hub.discovery import (
    discover_external_brokers,
    is_paper_trading_entry,
)
from custom_components.finance_hub.mariadb_kv import (
    _MARIADB_DETECT_CACHE,
    async_detect_mariadb,
)
from custom_components.finance_hub.provider_cache import ProviderCacheManager
from custom_components.finance_hub.providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_TRADING212,
)


def _entry(
    entry_id: str,
    title: str,
    data: dict,
    options: dict | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        entry_id=entry_id,
        title=title,
        data=data,
        options=options or {},
        disabled_by=None,
    )


def test_is_paper_trading_entry_variants() -> None:
    """Detect Alpaca Paper/Live, Trading 212 Demo/Live, flags, URLs, and titles."""
    assert is_paper_trading_entry(
        _entry(
            "a1",
            "Alpaca Markets (Paper)",
            {CONF_CONNECTION_TYPE: CONNECTION_TYPE_ALPACA, "trading_mode": "paper"},
        )
    )
    assert is_paper_trading_entry(
        _entry(
            "a2",
            "Alpaca Default",
            {CONF_CONNECTION_TYPE: CONNECTION_TYPE_ALPACA},
        )
    )
    assert not is_paper_trading_entry(
        _entry(
            "a3",
            "Alpaca Markets (Live)",
            {CONF_CONNECTION_TYPE: CONNECTION_TYPE_ALPACA, "trading_mode": "live"},
        )
    )
    assert is_paper_trading_entry(
        _entry(
            "t1",
            "Trading212 (Demo)",
            {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TRADING212, "environment": "demo"},
        )
    )
    assert not is_paper_trading_entry(
        _entry(
            "t2",
            "Trading212 (Live)",
            {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TRADING212, "environment": "live"},
        )
    )
    assert is_paper_trading_entry(_entry("x1", "Custom Account", {"paper": True}))
    assert is_paper_trading_entry(
        _entry("x2", "Broker (Demo)", {"base_url": "https://example.com"})
    )
    assert is_paper_trading_entry(
        _entry("x3", "Broker", {"base_url": "https://paper-api.alpaca.markets/v2"})
    )
    assert not is_paper_trading_entry(
        _entry("b1", "ING DiBa", {CONF_CONNECTION_TYPE: "fints"})
    )


def test_discover_excludes_paper_and_evicts_cached_alpaca() -> None:
    """Paper Alpaca is excluded by default, evicted from LKG cache, and opt-in."""
    alpaca_entry = _entry(
        "alp1",
        "Alpaca Markets (Paper)",
        {CONF_CONNECTION_TYPE: CONNECTION_TYPE_ALPACA, "trading_mode": "paper"},
    )
    t212_live_entry = _entry(
        "t212_1",
        "Trading212 (Live)",
        {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TRADING212, "environment": "live"},
    )
    alpaca_coord = SimpleNamespace(
        data={
            "cash": 100000.0,
            "portfolio_value": 100000.0,
            "positions": [{"symbol": "AAPL", "market_value": 10000.0}],
            "currency": "USD",
            "stale": False,
        },
        last_update_success=True,
    )
    t212_coord = SimpleNamespace(
        data={
            "cash_available": 500.0,
            "invested": 1500.0,
            "total_value": 2000.0,
            "positions": [{"ticker": "VWCE", "market_value": 1500.0}],
            "stale": False,
        },
        last_update_success=True,
    )
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(
            async_entries=lambda domain: (
                [alpaca_entry, t212_live_entry] if domain == DOMAIN else []
            )
        ),
        data={
            DOMAIN: {
                "alp1": alpaca_coord,
                "t212_1": t212_coord,
            }
        },
        states=None,
    )

    ext_default = discover_external_brokers(hass)
    assert "alpaca" not in ext_default["brokers"]
    assert "trading_212" in ext_default["brokers"]
    assert "alpaca" in ext_default["excluded_brokers"]
    assert ext_default["total_cash"] == 500.0
    assert ext_default["total_depot"] == 1500.0

    # Pre-seed stale Alpaca Paper cache and verify resolve_external_brokers evicts it
    store_data: dict = {
        "provider_lkg_cache": {
            "external": {
                "alpaca": {
                    "updated_at": datetime.now(UTC).isoformat(),
                    "info": {
                        "cash": 100000.0,
                        "depot_value": 0.0,
                        "positions_count": 0,
                    },
                    "accounts": [
                        {
                            "id": "alp_cash",
                            "broker": "Alpaca Markets",
                            "balance": 100000.0,
                        }
                    ],
                    "positions": [],
                }
            }
        }
    }
    mgr = ProviderCacheManager(store_data)
    resolved = mgr.resolve_external_brokers(ext_default)
    assert "alpaca" not in resolved["brokers"]
    assert "alpaca" not in store_data["provider_lkg_cache"]["external"]
    assert resolved["total_cash"] == 500.0

    # Opt-in include_paper_trading=True includes Alpaca again
    ext_with_paper = discover_external_brokers(hass, include_paper_trading=True)
    assert "alpaca" in ext_with_paper["brokers"]
    assert ext_with_paper["excluded_brokers"] == []
    assert ext_with_paper["total_cash"] == 100500.0


@pytest.mark.asyncio
async def test_async_detect_mariadb_caches_result() -> None:
    """async_detect_mariadb uses TTL cache so repeated calls avoid TCP probes."""
    _MARIADB_DETECT_CACHE.clear()
    with patch(
        "custom_components.finance_hub.mariadb_kv._probe_tcp",
        new=AsyncMock(return_value=False),
    ) as mock_probe:
        res1 = await async_detect_mariadb("test-db-host", 3307)
        res2 = await async_detect_mariadb("test-db-host", 3307)
        assert res1 == {"detected": False, "host": "test-db-host", "port": 3307}
        assert res2 == res1
        assert mock_probe.await_count == 2  # only first call probed both candidates
        res3 = await async_detect_mariadb("test-db-host", 3307, force=True)
        assert res3 == res1
        assert mock_probe.await_count == 4


@pytest.mark.asyncio
async def test_options_flow_skips_live_ecb_and_non_hub_mariadb() -> None:
    """Non-hub options flow skips MariaDB probe; Hub form open uses cached inflation."""
    from custom_components.finance_hub.options_flow import FinTSOptionsFlowHandler

    fints_entry = _entry(
        "f1",
        "ING DiBa",
        {CONF_CONNECTION_TYPE: "fints"},
    )
    handler = FinTSOptionsFlowHandler(fints_entry)
    handler.hass = SimpleNamespace(
        config_entries=SimpleNamespace(async_entries=lambda _d: [fints_entry]),
        data={DOMAIN: {}},
    )
    with patch(
        "custom_components.finance_hub.mariadb_kv.async_detect_mariadb",
        new=AsyncMock(
            return_value={"detected": False, "host": "core-mariadb", "port": 3306}
        ),
    ) as mock_maria:
        res = await handler.async_step_init()
        assert res["type"] == "form"
        mock_maria.assert_not_awaited()

    hub_entry = _entry(
        "h1",
        "Finance & Banking Hub",
        {CONF_CONNECTION_TYPE: "hub"},
        options={CONF_INFLATION_MODE: "auto"},
    )
    hub_coord = SimpleNamespace(
        history_store=SimpleNamespace(
            data={
                "inflation_cache": {
                    "rate": 2.4,
                    "fetched_at": datetime.now(UTC).isoformat(),
                }
            }
        ),
        data={"portfolio": {"inflation_rate": 2.4}},
    )
    hub_handler = FinTSOptionsFlowHandler(hub_entry)
    hub_handler.hass = SimpleNamespace(
        config_entries=SimpleNamespace(async_entries=lambda _d: [hub_entry]),
        data={DOMAIN: {"_hub_coordinator": hub_coord}},
    )
    with (
        patch(
            "custom_components.finance_hub.options_flow.async_fetch_ecb_rate",
            new=AsyncMock(return_value=9.9),
        ) as mock_ecb,
        patch(
            "custom_components.finance_hub.mariadb_kv.async_detect_mariadb",
            new=AsyncMock(
                return_value={"detected": False, "host": "core-mariadb", "port": 3306}
            ),
        ),
    ):
        res_hub = await hub_handler.async_step_init()
        assert res_hub["type"] == "form"
        mock_ecb.assert_not_awaited()


def test_device_info_deep_links() -> None:
    """Bank gateway and account devices link directly to Finance Hub panel views."""
    from custom_components.finance_hub.helpers import (
        build_finance_hub_url,
        get_account_device_info,
        get_bank_device_info,
    )

    assert (
        build_finance_hub_url(tab="settings", config_entry_id="abc123")
        == "homeassistant://navigate/finance-hub?tab=settings&config_entry=abc123"
    )
    assert (
        build_finance_hub_url(tab="banking", bank="ING DiBa")
        == "homeassistant://navigate/finance-hub?tab=banking&bank=ING+DiBa"
    )

    bank_entry = _entry(
        "entry_ing_1",
        "ING DiBa",
        {
            CONF_CONNECTION_TYPE: "fints",
            "bank_code": "50010517",
            "bank_name": "ING DiBa",
        },
    )
    bank_dev = get_bank_device_info(bank_entry)
    assert (
        bank_dev["configuration_url"]
        == "homeassistant://navigate/finance-hub?tab=settings&config_entry=entry_ing_1"
    )

    psd2_entry = _entry(
        "entry_rev_1",
        "Revolut (PSD2)",
        {CONF_CONNECTION_TYPE: "enable_banking", "eb_aspsp_name": "Revolut"},
    )
    psd2_dev = get_bank_device_info(psd2_entry)
    assert (
        psd2_dev["configuration_url"]
        == "homeassistant://navigate/finance-hub?tab=settings&config_entry=entry_rev_1"
    )

    acc_dev = get_account_device_info(
        bank_entry, "DE89500105175407324931", "INGDDEFFXXX", "50010517"
    )
    assert (
        dict(acc_dev)["configuration_url"]
        == "homeassistant://navigate/finance-hub?tab=banking&bank=ING"
    )
