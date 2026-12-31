"""Completeness tests for WS contracts, service coordinator filtering, TR token save, and sensor attrs."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from custom_components.finance_hub.history_store import FinTSHistoryStore
from custom_components.finance_hub.hub_coordinator import HUB_COORDINATOR_KEY
from custom_components.finance_hub.sensor_extra import FinTSLastTransactionSensor
from custom_components.finance_hub.services import async_setup_services
from custom_components.finance_hub.ws_api import async_setup_ws_api
from custom_components.finance_hub.ws_moneymanager import (
    async_register_moneymanager_ws,
)
from custom_components.finance_hub.ws_traderepublic import async_register_tr_ws


class _FakeConn:
    def __init__(self) -> None:
        self.results: list[tuple[int, Any]] = []
        self.errors: list[tuple[int, str, str]] = []

    def send_result(self, msg_id: int, payload: Any) -> None:
        self.results.append((msg_id, payload))

    def send_error(self, msg_id: int, code: str, message: str) -> None:
        self.errors.append((msg_id, code, message))


def _make_ws_api() -> tuple[dict[str, Any], Any]:
    handlers: dict[str, Any] = {}
    ws = MagicMock()
    def _attach_schema(schema: Any) -> Any:
        def _wrap(fn: Any) -> Any:
            fn._schema = schema
            return fn

        return _wrap

    ws.websocket_command = _attach_schema
    ws.require_admin = lambda fn: fn
    ws.async_response = lambda fn: fn

    def register(_hass: Any, fn: Any) -> None:
        cmd_type = fn._schema.get("type")
        if cmd_type:
            handlers[str(cmd_type)] = fn

    ws.async_register_command = register
    return handlers, ws


def _make_hass_with_hub() -> tuple[Any, Any]:
    hass = MagicMock()
    hass.config.path = lambda *parts: "/tmp/" + "/".join(parts)
    hub = MagicMock()
    store = FinTSHistoryStore(hass, "portfolio_hub")
    store._store.async_load = AsyncMock(return_value=None)  # type: ignore[method-assign]
    store._store.async_save = AsyncMock()  # type: ignore[method-assign]
    hub.history_store = store
    hub.async_recompute = AsyncMock()
    hub.data = {"transactions": [{"id": "t1"}, {"id": "t2"}]}
    hass.data = {DOMAIN: {HUB_COORDINATOR_KEY: hub}}
    return hass, hub


@pytest.mark.asyncio
async def test_ws_mark_tx_reviewed_toggle_and_mark_all() -> None:
    """ws_mark_tx_reviewed accepts single tx_id/reviewed toggle and mark_all."""
    hass, hub = _make_hass_with_hub()
    handlers, ws = _make_ws_api()
    async_register_moneymanager_ws(hass, ws)
    conn = _FakeConn()

    await handlers["finance_hub/mark_tx_reviewed"](
        hass, conn, {"id": 1, "tx_id": "t1", "reviewed": True}
    )
    assert hub.history_store.data["reviewed_tx_ids"] == ["t1"]
    assert hub.async_recompute.await_count == 1

    await handlers["finance_hub/mark_tx_reviewed"](
        hass, conn, {"id": 2, "tx_id": "t1", "reviewed": False}
    )
    assert hub.history_store.data["reviewed_tx_ids"] == []

    await handlers["finance_hub/mark_tx_reviewed"](
        hass, conn, {"id": 3, "mark_all": True}
    )
    assert hub.history_store.data["reviewed_tx_ids"] == ["t1", "t2"]


@pytest.mark.asyncio
async def test_ws_manual_account_real_estate_and_delete() -> None:
    """ws_upsert_manual_account allows real_estate and delete_manual_account removes it."""
    import homeassistant.components as ha_comp

    hass, hub = _make_hass_with_hub()
    handlers, ws = _make_ws_api()
    with (
        patch.dict("sys.modules", {"homeassistant.components.websocket_api": ws}),
        patch.object(ha_comp, "websocket_api", ws, create=True),
    ):
        async_setup_ws_api(hass)
    conn = _FakeConn()

    upsert_fn = handlers["finance_hub/upsert_manual_account"]
    acct_validator = next(
        v
        for k, v in upsert_fn._schema.items()
        if getattr(k, "schema", k) == "account_type"
    )
    assert "real_estate" in getattr(acct_validator, "container", acct_validator)
    await upsert_fn(
        hass,
        conn,
        {
            "id": 10,
            "account_id": "home_1",
            "name": "Home",
            "balance": 250000,
            "account_type": "real_estate",
            "currency": "EUR",
            "iban": "",
        },
    )
    assert "home_1" in hub.history_store.data["manual_accounts"]

    await handlers["finance_hub/delete_manual_account"](
        hass, conn, {"id": 11, "account_id": "home_1"}
    )
    assert "home_1" not in hub.history_store.data["manual_accounts"]
    assert conn.results[-1] == (11, {"ok": True, "removed": True})


@pytest.mark.asyncio
async def test_ws_tr_set_cookie_persists_tokens() -> None:
    """ws_tr_set_cookie must call keeper.async_save_tokens()."""
    hass, _hub = _make_hass_with_hub()
    coord = MagicMock()
    coord.config_entry.entry_id = "tr_1"
    coord.config_entry.data = {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE}
    coord.config_entry.options = {}
    coord.async_request_refresh = AsyncMock()
    keeper = MagicMock()
    keeper.async_save_tokens = AsyncMock()
    hass.data[DOMAIN]["tr_1"] = coord
    hass.data[DOMAIN]["tr_1_tr_keeper"] = keeper

    handlers, ws = _make_ws_api()
    async_register_tr_ws(hass, ws)
    conn = _FakeConn()

    await handlers["finance_hub/tr_set_cookie"](
        hass,
        conn,
        {"id": 20, "session_token": "tok_abc", "refresh_token": "ref_xyz", "entry_id": "tr_1"},
    )
    keeper.async_save_tokens.assert_awaited_once()
    assert conn.results[-1] == (20, {"ok": True})


def test_last_transaction_sensor_exposes_blueprint_attributes() -> None:
    """FinTSLastTransactionSensor exposes amount and currency without leaking applicant_name PII."""
    coord = MagicMock()
    coord.data = {
        "accounts": {
            "DE89370501980000012345": {
                "iban": "DE89370501980000012345",
                "currency": "EUR",
                "last_transaction": {
                    "date": "2026-12-20",
                    "amount": -55.25,
                    "currency": "EUR",
                    "purpose": "Supermarket",
                    "applicant_name": "REWE",
                },
            }
        }
    }
    entry = MagicMock()
    entry.entry_id = "bank_1"
    entry.options = {}
    sensor = FinTSLastTransactionSensor(coord, entry, "DE89370501980000012345", "1.0")
    attrs = sensor.extra_state_attributes
    assert attrs["amount"] == -55.25
    assert attrs["currency"] == "EUR"
    assert "applicant_name" not in attrs


@pytest.mark.asyncio
async def test_services_get_transactions_and_holdings_skip_non_coordinators() -> None:
    """Omitting entry_id must skip bool/callable/dict metadata in hass.data[DOMAIN]."""
    hass = MagicMock()
    registered: dict[str, Any] = {}
    hass.services.has_service = lambda _d, _s: False
    hass.services.async_register = lambda _d, name, fn, **_kw: registered.__setitem__(
        name, fn
    )

    bank_coord = MagicMock()
    bank_coord.data = {
        "accounts": {"DE001": {"account_number": "1"}},
        "holdings_accounts": {"DEP1": {}},
    }
    bank_coord.client.async_get_transactions = AsyncMock(return_value=[{"id": "tx1"}])
    bank_coord.client.async_get_holdings = AsyncMock(return_value=[{"isin": "IE001"}])

    hass.data = {
        DOMAIN: {
            "_marketplace_checked": True,
            "_stop_unsub": lambda: None,
            "_tr_login_devices": {},
            "bank_1": bank_coord,
        }
    }

    await async_setup_services(hass)
    call_tx = MagicMock()
    call_tx.data = {"iban": "DE001", "limit": 10}
    res_tx = await registered["get_transactions"](call_tx)
    assert res_tx["count"] == 1

    call_h = MagicMock()
    call_h.data = {"account": "DEP1"}
    res_h = await registered["get_holdings"](call_h)
    assert res_h["count"] == 1
