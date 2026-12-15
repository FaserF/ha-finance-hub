"""Tests for MariaDB unlimited retention, HubStore KV persistence, and live 1:1 options WS API."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_MARIADB_ENABLED,
    CONF_MARIADB_PASSWORD,
    CONF_RETENTION_DAYS,
    CONF_SCAN_INTERVAL,
    CONNECTION_TYPE_HUB,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)
from custom_components.finance_hub.history_store import FinTSHistoryStore
from custom_components.finance_hub.local_db import (
    async_load_history_from_local_db,
    async_sync_local_db,
)
from custom_components.finance_hub.mariadb_kv import HubStore
from custom_components.finance_hub.ws_options import async_register_options_ws


def test_history_store_unlimited_with_mariadb_and_retention_pruning() -> None:
    """When unlimited=True and retention_days=0, no 10k tx cap is enforced; retention_days>0 prunes."""
    hass = MagicMock()
    store = FinTSHistoryStore(hass, "hub_test")
    store.unlimited = True
    store.retention_days = 0

    today = datetime.now(UTC).strftime("%Y-%m-%d")
    old_date = (datetime.now(UTC) - timedelta(days=400)).strftime("%Y-%m-%d")
    txs = [
        {
            "id": f"tx_{i}",
            "account_id": "acc1",
            "date": today if i < 10040 else old_date,
            "amount": -1.0,
            "currency": "EUR",
            "purpose": f"item {i}",
        }
        for i in range(10050)
    ]
    added = store.upsert_transactions("acc1", txs)
    assert added == 10050
    assert len(store.data["transactions"]) == 10050

    store.retention_days = 30
    store.upsert_transactions("acc1", [])
    assert len(store.data["transactions"]) == 10040


@pytest.mark.asyncio
async def test_hub_store_uses_mariadb_kv_when_enabled() -> None:
    """HubStore saves to and loads from MariaDB fints_kv_store when Hub mariadb_enabled=True."""
    hub_entry = SimpleNamespace(
        entry_id="hub1",
        disabled_by=None,
        data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_HUB},
        options={CONF_MARIADB_ENABLED: True, CONF_MARIADB_PASSWORD: "secret"},
    )
    hass = MagicMock()
    hass.config_entries.async_entries.return_value = [hub_entry]

    async def _exec(fn):
        return fn()

    hass.async_add_executor_job = AsyncMock(side_effect=_exec)

    kv_mem: dict[str, str] = {}

    def _fake_save(_cfg, key, payload):
        kv_mem[key] = payload

    def _fake_load(_cfg, key):
        import json

        if key in kv_mem:
            return True, json.loads(kv_mem[key])
        return False, None

    with (
        patch("custom_components.finance_hub.mariadb_kv.Store") as mock_store_cls,
        patch(
            "custom_components.finance_hub.mariadb_kv._kv_save_sync",
            side_effect=_fake_save,
        ),
        patch(
            "custom_components.finance_hub.mariadb_kv._kv_load_sync",
            side_effect=_fake_load,
        ),
    ):
        mock_store_cls.return_value.async_save = AsyncMock()
        mock_store_cls.return_value.async_load = AsyncMock(return_value=None)
        hs = HubStore(hass, 1, "finance_hub_tr_test")
        await hs.async_save({"cash": 123.45})
        loaded = await hs.async_load()
        assert loaded == {"cash": 123.45}


@pytest.mark.asyncio
async def test_ws_options_roundtrip_and_password_preservation() -> None:
    """ws_get_all_options and ws_update_entry_options sync 1:1 with HA ConfigEntry options."""
    hub_entry = SimpleNamespace(
        entry_id="hub_1",
        domain=DOMAIN,
        title="Finance & Banking Hub",
        disabled_by=None,
        data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_HUB},
        options={
            CONF_MARIADB_ENABLED: True,
            CONF_MARIADB_PASSWORD: "keep_me",
            CONF_RETENTION_DAYS: 0,
        },
    )
    bank_entry = SimpleNamespace(
        entry_id="bank_1",
        domain=DOMAIN,
        title="ING (FinTS)",
        disabled_by=None,
        data={CONF_CONNECTION_TYPE: "fints"},
        options={CONF_SCAN_INTERVAL: 7200},
    )

    hass = MagicMock()
    hass.config_entries.async_entries.return_value = [hub_entry, bank_entry]
    hass.config_entries.async_get_entry.side_effect = lambda eid: (
        hub_entry if eid == "hub_1" else bank_entry
    )

    def _update_entry(entry, *, options=None):
        if options is not None:
            entry.options = options

    hass.config_entries.async_update_entry.side_effect = _update_entry

    commands: dict[str, object] = {}

    class _FakeWS:
        @staticmethod
        def websocket_command(schema):
            def _dec(fn):
                commands[schema["type"]] = fn
                return fn

            return _dec

        @staticmethod
        def async_response(fn):
            return fn

        @staticmethod
        def require_admin(fn):
            return fn

        @staticmethod
        def async_register_command(_hass, _fn):
            return None

    async_register_options_ws(hass, _FakeWS)
    conn = MagicMock()

    await commands["finance_hub/get_all_options"](hass, conn, {"id": 1})
    res = conn.send_result.call_args[0][1]
    assert res["hub"]["mariadb_password_set"] is True
    assert res["hub"]["options"][CONF_RETENTION_DAYS] == 0
    assert len(res["entries"]) == 1

    await commands["finance_hub/update_entry_options"](
        hass,
        conn,
        {
            "id": 2,
            "entry_id": "hub_1",
            "options": {CONF_RETENTION_DAYS: 365, CONF_MARIADB_PASSWORD: ""},
        },
    )
    assert hub_entry.options[CONF_MARIADB_PASSWORD] == "keep_me"
    assert hub_entry.options[CONF_RETENTION_DAYS] == 365

    await commands["finance_hub/update_entry_options"](
        hass,
        conn,
        {"id": 3, "entry_id": "bank_1", "options": {CONF_SCAN_INTERVAL: 10}},
    )
    assert bank_entry.options[CONF_SCAN_INTERVAL] == MIN_SCAN_INTERVAL


@pytest.mark.asyncio
async def test_local_sqlite_db_default_full_feature_parity(tmp_path) -> None:
    """Local SQLite DB (.storage/finance_hub.db) persists KV, history, and retention when MariaDB is off."""
    db_file = str(tmp_path / "finance_hub.db")
    hass = MagicMock()
    hass.config_entries.async_entries.return_value = []
    hass.config.path.side_effect = lambda *_parts: db_file

    async def _exec(fn):
        return fn()

    hass.async_add_executor_job = AsyncMock(side_effect=_exec)

    with patch("custom_components.finance_hub.mariadb_kv.Store") as mock_store_cls:
        mock_store_cls.return_value.async_save = AsyncMock()
        mock_store_cls.return_value.async_load = AsyncMock(return_value=None)
        hs = HubStore(hass, 1, "finance_hub.macro_cache")
        await hs.async_save({"values": {"ecb_deposit_rate": 2.5}})
        assert await hs.async_load() == {"values": {"ecb_deposit_rate": 2.5}}

    today = datetime.now(UTC).strftime("%Y-%m-%d")
    ok = await async_sync_local_db(
        hass,
        portfolio={
            "total_net_worth": 1000.0,
            "total_cash": 1000.0,
            "total_depot": 0.0,
            "etfs_total": 0.0,
            "stocks_total": 0.0,
            "crypto_total": 0.0,
            "all_positions": [],
        },
        transactions=[
            {
                "id": "tx_local_1",
                "account_id": "acc1",
                "date": today,
                "amount": -42.5,
                "currency": "EUR",
                "purpose": "Rewe",
            }
        ],
        own_ibans=set(),
        manual_accounts={"cash": {"name": "Cash", "balance": 100.0, "type": "cash"}},
        category_rules=[{"pattern": "rewe", "category": "Groceries"}],
        budgets={"Groceries": 400.0},
        retention_days=0,
    )
    assert ok is True
    loaded = await async_load_history_from_local_db(hass)
    assert loaded is not None
    assert "tx_local_1" in loaded["transactions"]
    assert loaded["budgets"]["Groceries"] == 400.0
