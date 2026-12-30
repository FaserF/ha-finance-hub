"""Unit tests for Trading 212 write orders and Yahoo Finance watchlist parsing."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.finance_hub.providers.trading212 import (
    Trading212AuthError,
    Trading212Client,
    Trading212Coordinator,
    Trading212PermissionError,
)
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
    live = Trading212Client(session=object(), api_key="k", api_secret="s", env="live")
    with pytest.raises(Exception, match="confirm_live"):
        await live.place_market_order("AAPL_US_EQ", 1.0, confirm_live=False)

    demo = Trading212Client(session=object(), api_key="k", api_secret="s", env="demo")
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
    )
    assert quote_res is not None
    assert quote_res["symbol"] == "^GDAXI"
    assert quote_res["price"] == 26305.62
    assert quote_res["currency"] == "EUR"


class _FakeT212Resp:
    def __init__(
        self,
        status: int,
        payload: object = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}
        self.content_length = None

    async def __aenter__(self) -> _FakeT212Resp:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def json(self) -> object:
        return self._payload


class _FakeT212Session:
    def __init__(self, handler: object) -> None:
        self._handler = handler

    def request(self, method: str, url: str, **kwargs: object) -> _FakeT212Resp:
        return self._handler(method, url, kwargs)  # type: ignore[operator]


@pytest.mark.asyncio
async def test_trading212_401_vs_403_and_429_reset() -> None:
    session_401 = _FakeT212Session(lambda m, u, kw: _FakeT212Resp(401))
    client_401 = Trading212Client(session_401, " k ", " s ", env="live")
    assert client_401._headers["Authorization"].startswith("Basic ")
    with pytest.raises(Trading212AuthError, match="401"):
        await client_401.verify()

    session_raw = _FakeT212Session(lambda m, u, kw: _FakeT212Resp(403))
    client_raw = Trading212Client(session_raw, "raw_key", "", env="live")
    assert client_raw._headers["Authorization"] == "raw_key"
    with pytest.raises(Trading212PermissionError, match="403"):
        await client_raw.verify()

    session_429 = _FakeT212Session(
        lambda m, u, kw: _FakeT212Resp(429, headers={"x-ratelimit-reset": "1799999999"})
    )
    client_429 = Trading212Client(session_429, "k", "s", env="live")
    with pytest.raises(UpdateFailed, match="1799999999"):
        await client_429.verify()


@pytest.mark.asyncio
async def test_trading212_fetch_all_tolerates_optional_403_but_raises_401() -> None:
    def _handler(method: str, url: str, kw: object) -> _FakeT212Resp:
        if url.endswith("/account/cash"):
            return _FakeT212Resp(200, {"free": 100.0, "invested": 200.0, "ppl": 25.0})
        if url.endswith("/portfolio"):
            return _FakeT212Resp(200, [])
        if url.endswith("/orders") or url.endswith("/pies"):
            return _FakeT212Resp(403)
        if url.endswith("/account/info"):
            return _FakeT212Resp(200, {"currencyCode": "EUR"})
        return _FakeT212Resp(200, [])

    client = Trading212Client(_FakeT212Session(_handler), "k", "s", env="live")
    data = await client.fetch_all()
    assert data["total_value"] == 325.0
    assert data["orders"] == []
    assert data["pies"] == []

    def _handler_opt_401(method: str, url: str, kw: object) -> _FakeT212Resp:
        if url.endswith("/orders"):
            return _FakeT212Resp(401)
        if url.endswith("/account/cash"):
            return _FakeT212Resp(200, {"free": 0.0})
        return _FakeT212Resp(200, [])

    client_opt_401 = Trading212Client(_FakeT212Session(_handler_opt_401), "k", "s", env="live")
    opt_data = await client_opt_401.fetch_all()
    assert opt_data["orders"] == []

    def _handler_core_401(method: str, url: str, kw: object) -> _FakeT212Resp:
        if url.endswith("/account/cash"):
            return _FakeT212Resp(401)
        return _FakeT212Resp(200, [])

    client_401 = Trading212Client(_FakeT212Session(_handler_core_401), "k", "s", env="live")
    with pytest.raises(Trading212AuthError):
        await client_401.fetch_all()


@pytest.mark.asyncio
async def test_trading212_coordinator_logs_and_triggers_reauth_on_401(
    caplog: pytest.LogCaptureFixture,
) -> None:
    entry = MagicMock()
    entry.entry_id = "t212_test"
    entry.title = "Trading212 (Live)"
    entry.data = {"api_key": "k", "api_secret": "s", "environment": "live"}
    entry.options = {"keep_cached_on_unavailable": False}
    hass = MagicMock()
    coord = Trading212Coordinator.__new__(Trading212Coordinator)
    coord.hass = hass
    coord.config_entry = entry
    coord.data = {}
    coord._store = MagicMock()
    coord.client = MagicMock()
    coord.client.fetch_all = AsyncMock(
        side_effect=Trading212AuthError("HTTP 401")
    )
    with caplog.at_level("WARNING"), pytest.raises(ConfigEntryAuthFailed):
        await coord._async_update_data()
    entry.async_start_reauth.assert_called_once_with(hass)
    assert "IP address" in caplog.text or "revoked" in caplog.text
