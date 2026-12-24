"""Unit tests for Trading 212 write orders and Yahoo Finance watchlist parsing."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from custom_components.finance_hub.providers.trading212 import Trading212Client
from custom_components.finance_hub.providers.yahoo import (
    _yahoo_get_json,
    async_fetch_yahoo_quote_and_chart,
)
from custom_components.finance_hub.providers.yahoo_watchlist import (
    parse_watchlist_symbols,
)


def test_parse_watchlist_symbols() -> None:
    assert parse_watchlist_symbols("^GDAXI, iwda.as; aapl\n^GDAXI") == [
        "^GDAXI",
        "IWDA.AS",
        "AAPL",
    ]
    assert parse_watchlist_symbols(["btc-usd", "EURUSD=X", "BTC-USD"]) == [
        "BTC-USD",
        "EURUSD=X",
    ]
    assert parse_watchlist_symbols("") == []


@pytest.mark.asyncio
async def test_trading212_order_guards_and_payloads() -> None:
    live = Trading212Client(session=object(), api_key="k", api_secret="s", env="live")  # type: ignore[arg-type]
    with pytest.raises(Exception, match="confirm_live"):
        await live.place_market_order("AAPL_US_EQ", 1.0, confirm_live=False)

    demo = Trading212Client(session=object(), api_key="k", api_secret="s", env="demo")  # type: ignore[arg-type]
    demo._request = AsyncMock(return_value={"id": 42, "status": "NEW"})  # type: ignore[method-assign]
    res = await demo.place_limit_order(
        "AAPL_US_EQ", 2.0, 180.5, time_validity="GOOD_TILL_CANCEL"
    )
    assert res["id"] == 42
    demo._request.assert_awaited_once_with(
        "POST",
        "/api/v0/equity/orders/limit",
        json_body={
            "ticker": "AAPL_US_EQ",
            "quantity": 2.0,
            "limitPrice": 180.5,
            "timeValidity": "GOOD_TILL_CANCEL",
        },
    )


class _FakeResp:
    def __init__(self, status: int, payload: dict | None = None) -> None:
        self.status = status
        self._payload = payload or {}

    async def __aenter__(self) -> _FakeResp:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def json(self, content_type: str | None = None) -> dict:
        return self._payload


class _FakeSession:
    def __init__(self, responses: list[_FakeResp]) -> None:
        self._responses = list(responses)
        self.urls: list[str] = []

    def get(self, url: str, **kwargs: object) -> _FakeResp:
        self.urls.append(url)
        return self._responses.pop(0)


@pytest.mark.asyncio
async def test_yahoo_fallback_query2_to_query1_on_429() -> None:
    payload = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "symbol": "^GDAXI",
                        "currency": "EUR",
                        "exchangeName": "GER",
                        "regularMarketPrice": 26305.62,
                        "chartPreviousClose": 25939.93,
                    },
                    "timestamp": [1798045200],
                    "indicators": {"quote": [{"close": [26305.62]}]},
                }
            ]
        }
    }
    session = _FakeSession([_FakeResp(429), _FakeResp(200, payload)])
    raw = await _yahoo_get_json(
        session, "/v8/finance/chart/%5EGDAXI?range=5d&interval=1h"
    )
    assert raw == payload
    assert session.urls[0].startswith("https://query2.finance.yahoo.com/")
    assert session.urls[1].startswith("https://query1.finance.yahoo.com/")

    session2 = _FakeSession([_FakeResp(429), _FakeResp(200, payload)])
    quote_res = await async_fetch_yahoo_quote_and_chart(
        session2, "^GDAXI", range_str="5d"
    )  # type: ignore[arg-type]
    assert quote_res is not None
    assert quote_res["symbol"] == "^GDAXI"
    assert quote_res["price"] == 26305.62
    assert quote_res["currency"] == "EUR"
