"""Unit tests covering ws_snapshot, ws_moneymanager, and ws_traderepublic."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_INCLUDE_PAPER_TRADING,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from custom_components.finance_hub.hub_coordinator import HUB_COORDINATOR_KEY
from custom_components.finance_hub.traderepublic_api import InvalidAuthError
from custom_components.finance_hub.ws_traderepublic import (
    _apply_tr_tokens,
    _get_tr_coord,
    async_register_tr_ws,
)


class _FakeWS:
    """Minimal websocket_api registry capturing handlers by command type."""

    ActiveConnection = object

    def __init__(self) -> None:
        self.commands: dict[str, object] = {}

    def websocket_command(self, schema):
        cmd_type = schema["type"]

        def _dec(fn):
            fn._ws_type = cmd_type
            return fn

        return _dec

    def require_admin(self, fn):
        return fn

    def async_response(self, fn):
        return fn

    def async_register_command(self, hass, fn) -> None:
        self.commands[fn._ws_type] = fn


class _FakeConn:
    def __init__(self) -> None:
        self.results: list[tuple[int, object]] = []
        self.errors: list[tuple[int, str, str]] = []

    def send_result(self, msg_id: int, payload: object = None) -> None:
        self.results.append((msg_id, payload))

    def send_error(self, msg_id: int, code: str, message: str) -> None:
        self.errors.append((msg_id, code, message))


def _make_jwt(exp: int) -> str:
    payload = (
        base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    )
    return f"h.{payload}.s"


def _make_hub(txs: list[dict] | None = None, monthly: list[dict] | None = None):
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


async def test_ws_traderepublic_commands(mock_hass) -> None:
    ws = _FakeWS()
    async_register_tr_ws(mock_hass, ws)
    conn = _FakeConn()
    hub = _make_hub()
    entry = MagicMock(
        entry_id="tr1",
        data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE},
        options={},
    )
    coord = SimpleNamespace(config_entry=entry, async_request_refresh=AsyncMock())
    keeper = MagicMock(async_save_tokens=AsyncMock())
    mock_hass.data[DOMAIN] = {
        HUB_COORDINATOR_KEY: hub,
        "tr1_tr_keeper": keeper,
        "_skip": object(),
        "tr1": coord,
    }
    assert _get_tr_coord(mock_hass, "tr1") is coord
    assert _get_tr_coord(mock_hass, "missing") is None

    _apply_tr_tokens(mock_hass, coord, "tok1", "rt1", "+49", "1234", "dev1")
    keeper.update_tokens.assert_called_once()

    fake_sess = MagicMock()
    fake_sess.__aenter__ = AsyncMock(return_value=fake_sess)
    fake_sess.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(
            "custom_components.finance_hub.ws_traderepublic.create_tr_http_session",
            return_value=fake_sess,
        ),
        patch(
            "custom_components.finance_hub.ws_traderepublic.async_web_login_init",
            new_callable=AsyncMock,
            return_value={"processId": "p1"},
        ),
        patch(
            "custom_components.finance_hub.ws_traderepublic.async_web_login_verify",
            new_callable=AsyncMock,
            return_value={"session_token": "s2", "refresh_token": "r2"},
        ),
    ):
        await ws.commands["finance_hub/tr_login_init"](
            mock_hass, conn, {"id": 1, "phone_number": "+49", "pin": "1234"}
        )
        await ws.commands["finance_hub/tr_login_verify"](
            mock_hass, conn, {"id": 2, "process_id": "p1", "code": "0000"}
        )
        assert conn.results[-1][1] == {"ok": True}

    with (
        patch(
            "custom_components.finance_hub.ws_traderepublic.create_tr_http_session",
            return_value=fake_sess,
        ),
        patch(
            "custom_components.finance_hub.ws_traderepublic.async_web_login_init",
            new_callable=AsyncMock,
            side_effect=InvalidAuthError("bad"),
        ),
        patch(
            "custom_components.finance_hub.ws_traderepublic.async_web_login_verify",
            new_callable=AsyncMock,
            side_effect=InvalidAuthError("bad"),
        ),
    ):
        await ws.commands["finance_hub/tr_login_init"](
            mock_hass, conn, {"id": 3, "phone_number": "+49", "pin": "0000"}
        )
        await ws.commands["finance_hub/tr_login_verify"](
            mock_hass, conn, {"id": 4, "process_id": "p2"}
        )
        assert len(conn.errors) == 2

    await ws.commands["finance_hub/tr_set_cookie"](
        mock_hass, conn, {"id": 5, "session_token": '"s3"', "refresh_token": "'r3'"}
    )
    assert conn.results[-1][1] == {"ok": True}

    await ws.commands["finance_hub/tr_login_verify"](
        mock_hass, conn, {"id": 50, "process_id": "p", "entry_id": "missing"}
    )
    await ws.commands["finance_hub/tr_set_cookie"](
        mock_hass, conn, {"id": 51, "session_token": "s", "entry_id": "missing"}
    )
    assert conn.errors[-1][1] == "not_ready"

    addon = MagicMock()
    addon.__aenter__ = AsyncMock(return_value=addon)
    addon.__aexit__ = AsyncMock(return_value=False)
    addon.async_probe_status = AsyncMock(
        return_value=(
            "http://addon:8080",
            {"is_logged_in": True, "ws_connected": True, "version": "2.0"},
        )
    )
    addon.async_fetch_qr = AsyncMock(
        side_effect=[
            (None, None),
            ("http://addon:8080", None),
            (
                "http://addon:8080",
                {"success": True, "qr_code": "img", "is_logged_in": False},
            ),
        ]
    )
    with patch(
        "custom_components.finance_hub.traderepublic_addon.TradeRepublicAddonClient",
        return_value=addon,
    ):
        await ws.commands["finance_hub/tr_addon_status"](mock_hass, conn, {"id": 6})
        assert conn.results[-1][1]["detected"] is True
        await ws.commands["finance_hub/tr_qr_code"](mock_hass, conn, {"id": 7})
        assert conn.results[-1][1]["error"] == "addon_unreachable"
        await ws.commands["finance_hub/tr_qr_code"](mock_hass, conn, {"id": 8})
        assert conn.results[-1][1]["error"] == "qr_unavailable"
        await ws.commands["finance_hub/tr_qr_code"](mock_hass, conn, {"id": 9})
        assert conn.results[-1][1]["qr_code"] == "img"
