"""Unit tests covering custom_components.finance_hub.hub_coordinator_helpers."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_MARIADB_ENABLED,
    CONNECTION_TYPE_HUB,
    DOMAIN,
)
from custom_components.finance_hub.hub_coordinator_helpers import (
    apply_display_name_map,
    async_fetch_ecb_rate,
    async_run_hub_db_sync,
    collect_fints_and_mm_data,
    compute_yield_by_range,
    hydrate_store_from_db,
    update_hub_device_metadata,
)
from custom_components.finance_hub.providers import CONNECTION_TYPE_MONEYMANAGER


class _FakeResp:
    def __init__(self, status: int, payload: object = None) -> None:
        self.status = status
        self._payload = payload

    async def json(self) -> object:
        return self._payload

    async def __aenter__(self) -> _FakeResp:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False


async def test_async_fetch_ecb_rate(mock_hass) -> None:
    payload = {
        "dataSets": [{"series": {"0:0": {"observations": {"0": [2.15], "1": [2.345]}}}}]
    }
    sess = MagicMock()
    sess.get = MagicMock(return_value=_FakeResp(200, payload))
    with patch(
        "custom_components.finance_hub.hub_coordinator_helpers.async_get_clientsession",
        return_value=sess,
    ):
        assert await async_fetch_ecb_rate(mock_hass, "https://ecb.test") == 2.35
        sess.get = MagicMock(return_value=_FakeResp(404))
        assert await async_fetch_ecb_rate(mock_hass, "https://ecb.test") is None
        sess.get = MagicMock(side_effect=RuntimeError("boom"))
        assert await async_fetch_ecb_rate(mock_hass, "https://ecb.test") is None


def test_hydrate_store_from_db() -> None:
    store = {
        "transactions": {"existing": {"amount": 1}},
        "snapshots": {},
        "manual_accounts": {},
        "budgets": {},
        "asset_overrides": {},
        "category_rules": [{"pattern": "REWE", "category": "Food"}],
        "financial_goals": [{"id": "keep"}],
        "exclusions": [],
    }
    loaded = {
        "transactions": {"existing": {"amount": 999}, "new_tx": {"amount": 5}},
        "budgets": {"Food": 300},
        "category_rules": [
            {"pattern": "REWE", "category": "Other"},
            {"pattern": "LIDL", "category": "Food"},
        ],
        "financial_goals": [{"id": "override"}],
        "ai_insights": {"summary": "ok"},
        "exclusions": ["ex1"],
    }
    hydrate_store_from_db(store, loaded)
    assert store["transactions"]["existing"] == {"amount": 1}
    assert store["transactions"]["new_tx"] == {"amount": 5}
    assert store["budgets"] == {"Food": 300}
    assert len(store["category_rules"]) == 2
    assert store["financial_goals"] == [{"id": "keep"}]
    assert store["ai_insights"] == {"summary": "ok"}
    assert store["exclusions"] == ["ex1"]


def test_collect_fints_and_mm_data() -> None:
    mm_coord = SimpleNamespace(
        connection_type=CONNECTION_TYPE_MONEYMANAGER, data={"x": 1}
    )
    mm_empty = SimpleNamespace(connection_type=CONNECTION_TYPE_MONEYMANAGER, data={})
    fints_entry = MagicMock()
    fints_entry.title = "DKB"
    fints_entry.data = {"account_names": {"DE89": "Main Giro"}}
    fints_entry.options = {}
    fints_coord = SimpleNamespace(connection_type="fints", entry=fints_entry)
    paper_entry = MagicMock(data={"trading_mode": "paper"})
    paper_coord = SimpleNamespace(connection_type="native_alpaca", entry=paper_entry)

    domain_data = {
        "_internal": object(),
        "excl": mm_coord,
        "mm1": mm_coord,
        "mm2": mm_empty,
    }
    cache_mgr = MagicMock()
    cache_mgr.resolve_fints_entry = MagicMock(
        side_effect=[
            {
                "bank_name": "DKB AG",
                "accounts": {
                    "DE89": {
                        "iban": "DE 89",
                        "owner_name": "Max Mustermann",
                        "balance": 1000,
                        "transactions": [{"id": "tx1"}],
                    }
                },
                "holdings_accounts": {"d1": {"positions": []}},
            },
            {
                "accounts": [
                    "skip",
                    {"iban": "DE11", "balance": 50},
                ]
            },
        ]
    )
    history = MagicMock()
    history.data = {"manual_accounts": {"m1": {"iban": "DE 99"}}}

    with (
        patch(
            "custom_components.finance_hub.hub_coordinator_helpers.extract_moneymanager_transactions",
            return_value=[{"id": "mm_t1"}],
        ),
        patch(
            "custom_components.finance_hub.hub_coordinator_helpers.extract_moneymanager_accounts",
            return_value=[
                {"name": "Bargeld", "balance": 100},
                {"name": "Checking", "balance": 500},
            ],
        ),
        patch(
            "custom_components.finance_hub.hub_coordinator_helpers.is_paper_trading_entry",
            side_effect=lambda e: e is paper_entry,
        ),
    ):
        accounts, holdings, ibans, names, mm_txs = collect_fints_and_mm_data(
            domain_data,
            [
                ("excl", fints_coord),
                ("b1", fints_coord),
                ("p1", paper_coord),
                ("b2", fints_coord),
            ],
            {"excl"},
            False,
            cache_mgr,
            history,
        )

    assert "mm1_Bargeld" in accounts
    assert "mm1_Checking" not in accounts
    assert accounts["b1_DE89"]["display_name"] == "Main Giro"
    assert "b2_DE11" in accounts
    assert "b1_d1" in holdings
    assert {"DE89", "DE11", "DE99"}.issubset(ibans)
    assert "Max Mustermann" in names
    assert mm_txs == [{"id": "mm_t1"}]
    history.upsert_transactions.assert_called_once()


def test_apply_display_name_map() -> None:
    portfolio = {
        "all_positions": [
            {"isin": "ie00b4l5y983", "name": "ISHARES CORE MSCI WORLD U.ETF"},
            {"isin": "US0378331005", "name": "Apple Inc."},
        ]
    }
    apply_display_name_map(portfolio, {})
    apply_display_name_map(portfolio, {"IE00B4L5Y983": "iShares MSCI World"})
    p0 = portfolio["all_positions"][0]
    assert p0["name"] == "iShares MSCI World"
    assert p0["raw_name"] == "ISHARES CORE MSCI WORLD U.ETF"
    assert portfolio["all_positions"][1]["name"] == "Apple Inc."


def test_update_hub_device_metadata(mock_hass) -> None:
    hub_entry = MagicMock(
        entry_id="hub123",
        disabled_by=None,
        data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_HUB},
    )
    mock_hass.config_entries.async_entries = MagicMock(return_value=[hub_entry])
    dev_old = SimpleNamespace(
        id="d1",
        name="Old",
        manufacturer="X",
        model="Y",
        configuration_url="",
    )
    dev_ok = SimpleNamespace(
        id="d2",
        name="Finance & Banking Hub",
        manufacturer="FaserF",
        model="Finance & Banking Hub",
        configuration_url="homeassistant://navigate/finance-hub?tab=settings&config_entry=hub123",
    )
    dev_reg = MagicMock()
    dev_reg.async_get_devices = MagicMock(return_value=[dev_old, dev_ok])
    with patch(
        "custom_components.finance_hub.hub_coordinator_helpers.dr.async_get",
        return_value=dev_reg,
    ):
        update_hub_device_metadata(mock_hass)
        dev_reg.async_update_device.assert_called_once()
        dev_reg.async_update_device.side_effect = RuntimeError("fail")
        update_hub_device_metadata(mock_hass)


async def test_async_run_hub_db_sync(mock_hass) -> None:
    history = MagicMock()
    history.data = {"manual_accounts": {}, "category_rules": [], "budgets": {}}
    with (
        patch(
            "custom_components.finance_hub.hub_coordinator_helpers.async_sync_mariadb",
            new_callable=AsyncMock,
        ) as m_maria,
        patch(
            "custom_components.finance_hub.hub_coordinator_helpers.async_sync_local_db",
            new_callable=AsyncMock,
        ) as m_local,
    ):
        await async_run_hub_db_sync(
            mock_hass,
            {CONF_MARIADB_ENABLED: True},
            history,
            {},
            [],
            set(),
            set(),
            365,
            True,
        )
        m_maria.assert_awaited_once()
        await async_run_hub_db_sync(
            mock_hass,
            {CONF_MARIADB_ENABLED: False},
            history,
            {},
            [],
            set(),
            set(),
            365,
            False,
        )
        m_local.assert_awaited_once()
        m_local.side_effect = RuntimeError("db down")
        await async_run_hub_db_sync(
            mock_hass,
            {CONF_MARIADB_ENABLED: False},
            history,
            {},
            [],
            set(),
            set(),
            365,
            False,
        )


def test_compute_yield_by_range() -> None:
    with patch(
        "custom_components.finance_hub.hub_coordinator_helpers.compute_yield_and_tax_summary",
        return_value={"yield": 0},
    ) as m:
        res = compute_yield_by_range([])
    assert set(res.keys()) == {"1D", "7D", "30D", "90D", "YTD", "1Y", "MAX"}
    assert m.call_count == 7
    assert DOMAIN == "finance_hub"
