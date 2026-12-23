"""Coverage tests for traderepublic_api.py."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.traderepublic_api import (
    CannotConnectError,
    InvalidAuthError,
    TradeRepublicAPIClient,
    TradeRepublicAPIError,
)


def _ws_mock(recv_items: list[str | None]) -> MagicMock:
    ws = MagicMock()
    ws.send = AsyncMock()
    ws.close = AsyncMock()
    ws.recv = AsyncMock(side_effect=recv_items)
    return ws


@pytest.mark.asyncio
async def test_mock_phone_shortcuts() -> None:
    client = TradeRepublicAPIClient("+49123456789", "1234")
    await client.connect()
    assert await client.verify_session() is True
    data = await client.fetch_portfolio_data(interest_rate=3.0)
    assert data["interest_rate"] == 3.0
    assert data["card_status"] == "ACTIVE"


@pytest.mark.asyncio
async def test_connect_success_and_bearer_strip() -> None:
    ws = _ws_mock(["26 connected {}"])
    client = TradeRepublicAPIClient("+491700000000", "1234", '  "Bearer tok123"  ')
    with patch(
        "custom_components.finance_hub.traderepublic_api.websockets.connect",
        new=AsyncMock(return_value=ws),
    ) as conn:
        await client.connect()
    sent_payload = json.loads(ws.send.await_args.args[0].split(" ", 2)[2])
    assert sent_payload["token"] == "tok123"
    assert "tr_session=tok123" in conn.await_args.kwargs["additional_headers"]["Cookie"]
    await client.close()
    ws.close.assert_awaited_once()
    assert client.ws is None


@pytest.mark.asyncio
async def test_connect_bearer_fallback_and_failure() -> None:
    ws = _ws_mock(["26 connected {}"])
    client = TradeRepublicAPIClient("+491700000000", "1234", "tok_abc")
    with patch(
        "custom_components.finance_hub.traderepublic_api.websockets.connect",
        new=AsyncMock(side_effect=[RuntimeError("HTTP 401"), ws]),
    ) as conn:
        await client.connect()
    assert conn.await_count == 2
    assert conn.await_args_list[1].kwargs["additional_headers"]["Authorization"] == (
        "Bearer tok_abc"
    )

    with (
        patch(
            "custom_components.finance_hub.traderepublic_api.websockets.connect",
            new=AsyncMock(
                side_effect=[RuntimeError("HTTP 401"), RuntimeError("still denied")]
            ),
        ),
        pytest.raises(InvalidAuthError),
    ):
        await client.connect()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handshake_resp", "exc_cls"),
    [
        ('26 error {"status":401,"message":"unauthorized"}', InvalidAuthError),
        ('26 error {"message":"unauthorized"}', CannotConnectError),
        ("26 weird", CannotConnectError),
        (None, CannotConnectError),
    ],
)
async def test_connect_handshake_errors(
    handshake_resp: str | None, exc_cls: type[Exception]
) -> None:
    ws = _ws_mock([handshake_resp])
    client = TradeRepublicAPIClient("+491700000000", "1234", "tok")
    with (
        patch(
            "custom_components.finance_hub.traderepublic_api.websockets.connect",
            new=AsyncMock(return_value=ws),
        ),
        pytest.raises(exc_cls),
    ):
        await client.connect()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("err", "exc_cls"),
    [
        (RuntimeError("HTTP 429 Too Many Requests"), CannotConnectError),
        (RuntimeError("network down"), CannotConnectError),
    ],
)
async def test_connect_transport_errors(
    err: Exception, exc_cls: type[Exception]
) -> None:
    client = TradeRepublicAPIClient("+491700000000", "1234")
    with (
        patch(
            "custom_components.finance_hub.traderepublic_api.websockets.connect",
            new=AsyncMock(side_effect=err),
        ),
        pytest.raises(exc_cls),
    ):
        await client.connect()


@pytest.mark.asyncio
async def test_verify_session_paths() -> None:
    client = TradeRepublicAPIClient("+491700000000", "1234", None)
    assert await client.verify_session() is False

    client.session_token = "tok"
    client.ws = _ws_mock([None, "99 A {}", "1 A {}"])
    assert await client.verify_session() is True

    client._msg_id = 1
    client.ws = _ws_mock(['1 E {"error":"expired"}'])
    assert await client.verify_session() is False

    client._msg_id = 1
    client.ws = MagicMock(
        send=AsyncMock(side_effect=RuntimeError("boom")),
        recv=AsyncMock(return_value=None),
    )
    assert await client.verify_session() is False

    client._msg_id = 1
    client.ws = _ws_mock([])
    with patch("time.time", side_effect=[0.0, 10.0]):
        assert await client.verify_session() is False


@pytest.mark.asyncio
async def test_fetch_portfolio_full_happy_path() -> None:
    portfolio = {
        "categories": [
            {
                "positions": [
                    {
                        "isin": "DE0001",
                        "name": "DirectVal",
                        "netSize": 2,
                        "averageBuyIn": 50,
                        "netValue": 120,
                        "exchangeIds": ["XET"],
                    },
                    {
                        "isin": "DE0002",
                        "name": "ProfitVal",
                        "netSize": 1,
                        "averageBuyIn": 100,
                        "unrealisedProfit": 15,
                    },
                    {
                        "isin": "XF0001",
                        "name": "BTC",
                        "instrumentType": "crypto",
                        "netSize": 1,
                        "averageBuyIn": 200,
                    },
                    {
                        "isin": "BAD1",
                        "name": "BadFloat",
                        "netSize": "oops",
                        "averageBuyIn": 1,
                    },
                ]
            }
        ]
    }
    messages = [
        None,
        "1 A not-json",
        f"1 A {json.dumps(portfolio)}",
        '2 A {"amount": 500.0, "interestRate": 0.035, "availableTaxExemption": 1000, "usedTaxExemption": 50}',
        '3 A {"savingsPlans": [{}, {}]}',
        '4 A {"status": "ACTIVE", "savebackEarned": 5.0, "savebackLimit": 15.0}',
        '5 A {"items": [{"title": "Div", "subtitle": "P", "amount": {"value": 10.0}, "timestamp": 1}]}',
        '6 A {"last": {"price": 100.0}}',
        '7 A {"last": {"price": 115.0}}',
        '8 A {"last": {"price": 250.0}}',
        '9 A {"last": {"price": 1.0}}',
    ]
    client = TradeRepublicAPIClient("+491700000000", "1234", "tok")
    client.ws = _ws_mock(messages)
    res = await client.fetch_portfolio_data()

    assert res["available_cash"] == 500.0
    assert res["savings_plans_count"] == 2
    assert res["card_status"] == "ACTIVE"
    assert res["card_saveback_earned"] == 5.0
    assert res["invested_capital"] == 400.0
    assert res["net_value"] == 985.0
    assert res["total_profit"] == 85.0
    assert res["interest_rate"] == 3.5
    assert res["recent_transactions"][0]["title"] == "Div"
    sent = [c.args[0] for c in client.ws.send.await_args_list]
    assert any("XF0001.BHS" in s for s in sent)
    assert any("DE0001.XET" in s for s in sent)
    assert any("unsub 1" == s for s in sent)


@pytest.mark.asyncio
async def test_fetch_portfolio_errors_and_optional_sub_failures() -> None:
    client = TradeRepublicAPIClient("+491700000000", "1234", None)
    with pytest.raises(InvalidAuthError):
        await client.fetch_portfolio_data()

    client.session_token = "tok"
    client.ws = _ws_mock(["badid E {}", '1 E {"err":"expired"}'])
    with pytest.raises(InvalidAuthError):
        await client.fetch_portfolio_data()

    client._msg_id = 1
    client.ws = _ws_mock(
        [
            '1 A {"categories": []}',
            '2 A {"amount": 100.0}',
            "3 E {}",
            "4 E {}",
            "5 E {}",
        ]
    )
    res = await client.fetch_portfolio_data(interest_rate=4.0)
    assert res["available_cash"] == 100.0
    assert res["net_value"] == 100.0
    assert res["total_profit_percent"] == 0.0
    assert res["interest_rate"] == 4.0

    client._msg_id = 1
    client.ws = _ws_mock([])
    with (
        patch("time.time", side_effect=[0.0, 10.0]),
        pytest.raises(InvalidAuthError, match="no portfolio/cash"),
    ):
        await client.fetch_portfolio_data()

    client._msg_id = 1
    client.ws = MagicMock(
        send=AsyncMock(side_effect=RuntimeError("socket crash")),
        recv=AsyncMock(return_value=None),
    )
    with pytest.raises(TradeRepublicAPIError, match="Data fetch failed"):
        await client.fetch_portfolio_data()


@pytest.mark.asyncio
async def test_recv_timeout_and_closed_ws() -> None:
    client = TradeRepublicAPIClient("+491700000000", "1234", "tok")
    assert await client._recv() is None
    await client._send("ping")
    await client.close()

    ws = MagicMock()
    ws.recv = AsyncMock(side_effect=TimeoutError)
    client.ws = ws
    assert await client._recv() is None


@pytest.mark.asyncio
async def test_fetch_portfolio_phase2_skips_bad_messages() -> None:
    msgs: list[Any] = [
        '1 A {"categories": [{"positions": [{"isin": "DE1", "netSize": 1, "averageBuyIn": 10}]}]}',
        '2 A {"amount": 0}',
        '3 A {"savingsPlans": []}',
        '4 A {"status": "INACTIVE"}',
        '5 A {"items": []}',
        None,
        "6 A bad-json",
        '6 A {"last": {"price": 20}}',
    ]
    client = TradeRepublicAPIClient("+491700000000", "1234", "tok")
    client.ws = _ws_mock(msgs)
    res = await client.fetch_portfolio_data()
    assert res["holdings"][0]["value"] == 20.0
