"""Unit tests for Trading 212 write orders and Yahoo Finance watchlist parsing."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from custom_components.finance_hub.providers.trading212 import Trading212Client
from custom_components.finance_hub.providers.yahoo_watchlist import (
    parse_watchlist_symbols,
)


def test_parse_watchlist_symbols() -> None:
    assert parse_watchlist_symbols("^GDAXI, iwda.as; aapl\n^GDAXI") == ["^GDAXI", "IWDA.AS", "AAPL"]
    assert parse_watchlist_symbols(["btc-usd", "EURUSD=X", "BTC-USD"]) == ["BTC-USD", "EURUSD=X"]
    assert parse_watchlist_symbols("") == []


@pytest.mark.asyncio
async def test_trading212_order_guards_and_payloads() -> None:
    live = Trading212Client(session=object(), api_key="k", api_secret="s", env="live")  # type: ignore[arg-type]
    with pytest.raises(Exception, match="confirm_live"):
        await live.place_market_order("AAPL_US_EQ", 1.0, confirm_live=False)

    demo = Trading212Client(session=object(), api_key="k", api_secret="s", env="demo")  # type: ignore[arg-type]
    demo._request = AsyncMock(return_value={"id": 42, "status": "NEW"})  # type: ignore[method-assign]
    res = await demo.place_limit_order("AAPL_US_EQ", 2.0, 180.5, time_validity="GOOD_TILL_CANCEL")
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
