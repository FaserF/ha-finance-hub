"""Unit tests covering ws_snapshot, ws_moneymanager, and ws_traderepublic."""

from __future__ import annotations

import base64
import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_INCLUDE_PAPER_TRADING,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from custom_components.finance_hub.hub_coordinator import HUB_COORDINATOR_KEY
from custom_components.finance_hub.providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)
from custom_components.finance_hub.ws_moneymanager import (
    _get_mm_coord_and_entry,
    async_register_moneymanager_ws,
)
from custom_components.finance_hub.ws_snapshot import (
    _downsample_snapshots,
    _jwt_ttl,
    build_copilot_snapshot,
)


class _FakeWS:
    """Minimal websocket_api registry capturing handlers by command type."""

    ActiveConnection = object

    def __init__(self) -> None:
        self.commands: dict[str, Any] = {}

    def websocket_command(self, schema: dict[Any, Any]) -> Any:
        cmd_type = schema["type"]

        def _dec(fn: Any) -> Any:
            fn._ws_type = cmd_type
            return fn

        return _dec

    def require_admin(self, fn: Any) -> Any:
        return fn

    def async_response(self, fn: Any) -> Any:
        return fn

    def async_register_command(self, hass: Any, fn: Any) -> None:
        self.commands[fn._ws_type] = fn


class _FakeConn:
    def __init__(self) -> None:
        self.results: list[tuple[int, Any]] = []
        self.errors: list[tuple[int, str, str]] = []

    def send_result(self, msg_id: int, payload: Any = None) -> None:
        self.results.append((msg_id, payload))

    def send_error(self, msg_id: int, code: str, message: str) -> None:
        self.errors.append((msg_id, code, message))


def _make_jwt(exp: int) -> str:
    payload = (
        base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    )
    return f"h.{payload}.s"


def _make_hub(
    txs: list[dict[str, Any]] | None = None,
    monthly: list[dict[str, Any]] | None = None,
) -> Any:
    tx_list = txs if txs is not None else []
    store = MagicMock()
    store.async_load = AsyncMock()
    store.async_save = AsyncMock()
    store.get_recent_snapshots = MagicMock(
        return_value=[{"date": f"2026-01-{i:02d}", "net_worth": i} for i in range(1, 5)]
    )
    store.get_all_transactions = MagicMock(return_value=tx_list)
    store.upsert_transactions = MagicMock()
    store.data = {
        "transactions": {"t1": {"id": "t1"}},
        "category_rules": [],
        "manual_accounts": {"m1": {"name": "Cash", "iban": "DE89370501980000012345"}},
        "budgets": {"Food": 400},
        "recurring_rules": [],
        "reviewed_tx_ids": [],
    }
    hub = SimpleNamespace(
        data={
            "portfolio": {"net_worth": 1000},
            "analytics": {"monthly_series": monthly or []},
            "transactions": tx_list,
            "own_ibans": [],
            "own_names": [],
            "degraded_providers": [{"name": "Test Bank"}],
        },
        history_store=store,
        async_recompute=AsyncMock(),
        _get_hub_options=lambda: {CONF_INCLUDE_PAPER_TRADING: True},
    )
    return hub


# --- ws_snapshot ---


def test_jwt_ttl_and_downsample() -> None:
    assert _jwt_ttl(None) is None
    assert _jwt_ttl("not.jwt") is None
    assert _jwt_ttl("a.!!!.c") is None
    future = int(time.time()) + 120
    ttl = _jwt_ttl(_make_jwt(future))
    assert ttl is not None and 100 <= ttl <= 120
    assert _jwt_ttl(_make_jwt(int(time.time()) - 10)) == 0

    small = [{"i": i} for i in range(5)]
    assert _downsample_snapshots(small, 10) == small
    big = [{"i": i} for i in range(1000)]
    ds = _downsample_snapshots(big, 50)
    assert len(ds) == 50 and ds[0]["i"] == 0 and ds[-1]["i"] == 999


def test_build_copilot_snapshot_all_providers(mock_hass: Any) -> None:
    def _entry(
        eid: str,
        title: str,
        ctype: str,
        disabled: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> Any:
        e = MagicMock()
        e.entry_id = eid
        e.title = title
        e.disabled_by = disabled
        e.data = {CONF_CONNECTION_TYPE: ctype, **(extra or {})}
        e.options = {}
        return e

    entries = [
        _entry("dis", "Disabled", "fints", disabled="user"),
        _entry("hub", "Hub", CONNECTION_TYPE_HUB),
        _entry(
            "tr",
            "TR",
            CONNECTION_TYPE_TR_NATIVE,
            extra={
                CONF_TR_PHONE_NUMBER: "+491701234567",
                CONF_TR_SESSION_TOKEN: _make_jwt(int(time.time()) + 60),
            },
        ),
        _entry("t212", "T212", CONNECTION_TYPE_TRADING212),
        _entry("alp", "Alpaca", CONNECTION_TYPE_ALPACA),
        _entry("ff", "FF", CONNECTION_TYPE_FINANZFLUSS),
        _entry("mm", "MM", CONNECTION_TYPE_MONEYMANAGER),
        _entry("fints", "DKB", "fints"),
        _entry("none", "Empty", "fints"),
    ]
    mock_hass.config_entries.async_entries = MagicMock(return_value=entries)
    mock_hass.data[DOMAIN] = {
        "tr": SimpleNamespace(
            last_update_success=True,
            data={"available_cash": 100, "exemption_total": 1000},
        ),
        "tr_tr_keeper": SimpleNamespace(last_ok=True),
        "t212": SimpleNamespace(
            last_update_success=True, data={"free_cash": 50, "currency": "EUR"}
        ),
        "alp": SimpleNamespace(
            last_update_success=True, data={"cash": 200, "currency": "USD"}
        ),
        "ff": SimpleNamespace(
            last_update_success=True,
            data={"accounts": ["skip", {"name": "FF Cash", "balance": 300}]},
        ),
        "mm": SimpleNamespace(
            last_update_success=True,
            server_available=True,
            data={
                "dashboard_data": {
                    "assetRatio": [{"assetName": "Wallet", "assetMoney": "1,200"}]
                }
            },
        ),
        "fints": SimpleNamespace(
            last_update_success=True,
            data={
                "bank_name": "DKB",
                "accounts": {"a1": {"iban": "DE89370501980000012345", "balance": 500}},
            },
        ),
    }
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    hub = _make_hub(
        txs=[
            {"id": "1", "date": today, "amount": 2000.0},
            {"id": "2", "date": today, "amount": -500.0},
            {"id": "3", "date": today, "amount": -100.0, "is_internal": True},
        ]
    )
    snap = build_copilot_snapshot(mock_hass, hub)
    assert snap["traderepublic"]["keep_alive_ok"] is True
    assert len(snap["accounts"]) == 6
    assert snap["analytics"]["cashflow_by_range"]["30D"]["income"] == 2000.0
    assert snap["analytics"]["cashflow_by_range"]["30D"]["expenses"] == 500.0
    # Second call hits cashflow cache
    snap2 = build_copilot_snapshot(mock_hass, hub)
    assert snap2["analytics"]["cashflow_by_range"]["30D"]["net"] == 1500.0

    # Fallback to monthly_series when no tx
    hub_empty = _make_hub(
        txs=[], monthly=[{"month": today[:7], "income": 900, "expenses": 300}]
    )
    snap_m = build_copilot_snapshot(mock_hass, hub_empty)
    assert snap_m["analytics"]["cashflow_by_range"]["1Y"]["income"] == 900.0


# --- ws_moneymanager ---


async def test_ws_moneymanager_commands(mock_hass: Any) -> None:
    ws = _FakeWS()
    async_register_moneymanager_ws(mock_hass, ws)
    conn = _FakeConn()
    hub = _make_hub()
    mock_hass.data[DOMAIN] = {}

    # Hub not ready guards
    await ws.commands["finance_hub/add_manual_transaction"](
        mock_hass,
        conn,
        {"id": 1, "tx_type": "expense", "amount": 10, "date": "2026-01-01"},
    )
    for cmd, extra in (
        ("delete_manual_transaction", {}),
        (
            "set_recurring_rule",
            {
                "name": "G",
                "tx_type": "expense",
                "amount": 1,
                "cadence": "monthly",
                "start_date": "2026-01-01",
            },
        ),
        ("delete_recurring_rule", {}),
        ("import_from_moneymanager", {}),
        ("export_to_moneymanager", {}),
        ("set_position_tag", {"identifier": "X", "tag": "T"}),
        ("set_goal", {"name": "G", "target_amount": 10}),
        ("delete_goal", {}),
        ("mark_tx_reviewed", {}),
    ):
        await ws.commands[f"finance_hub/{cmd}"](mock_hass, conn, {"id": 99, **extra})
    assert len(conn.errors) == 10 and all(e[1] == "not_ready" for e in conn.errors)

    mock_hass.data[DOMAIN][HUB_COORDINATOR_KEY] = hub
    await ws.commands["finance_hub/add_manual_transaction"](
        mock_hass,
        conn,
        {
            "id": 2,
            "tx_type": "income",
            "amount": 50,
            "date": "2026-01-02",
            "note": "Gift",
        },
    )
    await ws.commands["finance_hub/delete_manual_transaction"](
        mock_hass, conn, {"id": 3, "tx_id": "t1"}
    )
    await ws.commands["finance_hub/set_recurring_rule"](
        mock_hass,
        conn,
        {
            "id": 4,
            "rule_id": "r1",
            "name": "Gym",
            "tx_type": "expense",
            "amount": 30,
            "cadence": "monthly",
            "start_date": "2026-01-01",
            "dry_run": True,
        },
    )
    await ws.commands["finance_hub/set_recurring_rule"](
        mock_hass,
        conn,
        {
            "id": 5,
            "rule_id": "r1",
            "name": "Gym",
            "tx_type": "expense",
            "amount": 30,
            "cadence": "monthly",
            "start_date": "2026-01-01",
        },
    )
    await ws.commands["finance_hub/delete_recurring_rule"](
        mock_hass, conn, {"id": 6, "rule_id": "r1"}
    )
    await ws.commands["finance_hub/set_position_tag"](
        mock_hass, conn, {"id": 7, "identifier": "IE1", "tag": "Core"}
    )
    await ws.commands["finance_hub/set_position_tag"](
        mock_hass, conn, {"id": 8, "identifier": "IE1", "tag": ""}
    )
    await ws.commands["finance_hub/set_goal"](
        mock_hass, conn, {"id": 9, "goal_id": "g1", "name": "Car", "target_amount": 10000}
    )
    await ws.commands["finance_hub/delete_goal"](
        mock_hass, conn, {"id": 10, "goal_id": "g1"}
    )
    await ws.commands["finance_hub/mark_tx_reviewed"](
        mock_hass, conn, {"id": 11, "tx_ids": ["a"], "mark_all": True}
    )

    # No MM entry configured
    mock_hass.config_entries.async_entries = MagicMock(return_value=[])
    assert _get_mm_coord_and_entry(mock_hass) == (None, None)
    await ws.commands["finance_hub/import_from_moneymanager"](
        mock_hass, conn, {"id": 12}
    )
    assert conn.errors[-1][1] == "not_found"
    await ws.commands["finance_hub/remove_moneymanager_entry"](
        mock_hass, conn, {"id": 13}
    )
    assert conn.results[-1][1]["removed"] is False
    await ws.commands["finance_hub/export_to_moneymanager"](
        mock_hass, conn, {"id": 14, "mode": "push"}
    )
    assert conn.errors[-1][1] == "not_found"
    await ws.commands["finance_hub/export_to_moneymanager"](
        mock_hass, conn, {"id": 15, "mode": "tsv", "dry_run": True}
    )
    assert conn.results[-1][1]["tsv"] == ""

    # With MM entry configured
    mm_entry = MagicMock(
        entry_id="mm1", data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_MONEYMANAGER}
    )
    mm_coord = SimpleNamespace(
        client=MagicMock(create_entry=AsyncMock(return_value=True)), data={}
    )
    mock_hass.config_entries.async_entries = MagicMock(return_value=[mm_entry])
    mock_hass.config_entries.async_remove = AsyncMock()
    mock_hass.data[DOMAIN]["mm1"] = mm_coord
    hub.data["transactions"] = [
        {"id": "m1", "date": "2026-01-01", "amount": -12.0, "source": "manual"}
    ]

    with (
        patch(
            "custom_components.finance_hub.ws_moneymanager.async_fetch_all_moneymanager_history",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch(
            "custom_components.finance_hub.ws_moneymanager.import_moneymanager_to_history_store",
            return_value={"imported": 0},
        ),
        patch(
            "custom_components.finance_hub.ws_moneymanager.async_resolve_informer",
            new_callable=AsyncMock,
            return_value={"name": "ETF"},
        ),
        patch("custom_components.finance_hub.ws_moneymanager.async_get_clientsession"),
    ):
        await ws.commands["finance_hub/import_from_moneymanager"](
            mock_hass, conn, {"id": 16, "dry_run": False}
        )
        await ws.commands["finance_hub/export_to_moneymanager"](
            mock_hass, conn, {"id": 17, "mode": "push", "dry_run": True}
        )
        await ws.commands["finance_hub/export_to_moneymanager"](
            mock_hass, conn, {"id": 18, "mode": "push", "dry_run": False}
        )
        await ws.commands["finance_hub/remove_moneymanager_entry"](
            mock_hass, conn, {"id": 19, "dry_run": True}
        )
        await ws.commands["finance_hub/remove_moneymanager_entry"](
            mock_hass, conn, {"id": 20, "dry_run": False}
        )
        await ws.commands["finance_hub/informer_lookup"](
            mock_hass, conn, {"id": 21, "query": "IE00B4L5Y983"}
        )
    mm_coord.client.create_entry.assert_awaited_once()
    mock_hass.config_entries.async_remove.assert_awaited_once_with("mm1")


# --- ws_traderepublic ---
