"""Unit tests covering Yahoo/JustETF resolvers and ProvidersFlowMixin."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.finance_hub.const import CONF_CONNECTION_TYPE
from custom_components.finance_hub.providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)
from custom_components.finance_hub.providers.alpaca import AlpacaAuthError
from custom_components.finance_hub.providers.finanzfluss import (
    FinanzflussAuthError,
    FinanzflussOTPRequired,
)
from custom_components.finance_hub.providers.flows import ProvidersFlowMixin
from custom_components.finance_hub.providers.moneymanager import MoneyManagerAuthError
from custom_components.finance_hub.providers.trading212 import Trading212AuthError
from custom_components.finance_hub.providers.yahoo import (
    _is_valid_isin,
    async_fetch_justetf_daily_history,
    async_fetch_yahoo_daily_history,
    async_fetch_yahoo_quote_and_chart,
)
from tests.conftest import MockConfigFlow


class _Resp:
    def __init__(self, status: int = 200, payload: object = None) -> None:
        self.status, self._payload = status, payload

    async def json(self, content_type: str | None = None) -> object:
        return self._payload

    async def __aenter__(self) -> _Resp:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False


class _Session:
    def __init__(self, handler) -> None:
        self._handler = handler

    def get(self, url: str, **kwargs):
        res = self._handler(url)
        if isinstance(res, Exception):
            raise res
        return res


class _Flow(ProvidersFlowMixin, MockConfigFlow):
    def __init__(self, hass, reauth_entry=None) -> None:
        super().__init__()
        self.hass, self._reauth_entry = hass, reauth_entry
        self._ff_email, self._ff_password = "", ""


def test_is_valid_isin() -> None:
    assert _is_valid_isin("IE00B4L5Y983") is True
    assert _is_valid_isin("ie00b4l5y983 ") is True
    assert _is_valid_isin("123456789012") is False
    assert _is_valid_isin("SHORT") is False
    assert _is_valid_isin("IE00-4L5Y983") is False


async def test_yahoo_quote_and_chart_paths() -> None:
    assert (
        await async_fetch_yahoo_quote_and_chart(_Session(lambda u: None), "  ") is None
    )

    def _ok(url: str):
        if "search" in url:
            return _Resp(200, {"quotes": [{"symbol": "IWDA.AS"}]})
        return _Resp(
            200,
            {
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "exchangeName": "AMS",
                                "currency": "EUR",
                                "regularMarketPrice": 110.0,
                                "chartPreviousClose": 100.0,
                                "fiftyTwoWeekHigh": 120.0,
                                "fiftyTwoWeekLow": 80.0,
                            },
                            "timestamp": [1700000000, 1700086400],
                            "indicators": {"quote": [{"close": [100.0, None]}]},
                        }
                    ]
                }
            },
        )

    res = await async_fetch_yahoo_quote_and_chart(_Session(_ok), "IE00B4L5Y983", "5d")
    assert res is not None and res["symbol"] == "IWDA.AS" and res["change_pct"] == 10.0
    assert res["chart_points"] == [{"ts": 1700000000, "close": 100.0}]

    seen: list[str] = []

    def _direct(url: str):
        seen.append(url)
        return _Resp(
            200,
            {
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "regularMarketPrice": 50,
                                "chartPreviousClose": "bad",
                            },
                            "timestamp": [],
                            "indicators": {},
                        }
                    ]
                }
            },
        )

    res2 = await async_fetch_yahoo_quote_and_chart(_Session(_direct), "AAPL", "1y")
    assert (
        res2 is not None
        and res2["change_pct"] is None
        and all("search" not in u for u in seen)
    )

    for handler, q in (
        (lambda u: RuntimeError("net"), "IE00B4L5Y983"),
        (lambda u: _Resp(500), "AAPL"),
        (lambda u: RuntimeError("chart"), "AAPL"),
        (lambda u: _Resp(200, {"chart": {"result": []}}), "AAPL"),
    ):
        assert await async_fetch_yahoo_quote_and_chart(_Session(handler), q) is None


async def test_yahoo_daily_history_paths() -> None:
    assert await async_fetch_yahoo_daily_history(_Session(lambda u: None), "") is None

    def _search_de(url: str):
        if "search" in url:
            return _Resp(
                200,
                {
                    "quotes": [
                        "skip",
                        {"symbol": "IWDA.L", "shortname": "London"},
                        {"symbol": "EUNL.DE", "longname": "iShares World EUR"},
                    ]
                },
            )
        return _Resp(
            200,
            {
                "chart": {
                    "result": [
                        {
                            "meta": {"longName": "Core MSCI World", "currency": "eur"},
                            "timestamp": [1704067200, 1704153600],
                            "indicators": {"quote": [{"close": [80.0, 0.0]}]},
                        }
                    ]
                }
            },
        )

    res = await async_fetch_yahoo_daily_history(_Session(_search_de), "IE00B4L5Y983")
    assert res is not None and res["symbol"] == "EUNL.DE" and res["currency"] == "EUR"
    assert res["daily_closes"] == {"2024-01-01": 80.0}

    for handler, q in (
        (
            lambda u: _Resp(
                200,
                {
                    "chart": {
                        "result": [
                            {
                                "meta": {},
                                "timestamp": [1],
                                "indicators": {"quote": [{"close": [None]}]},
                            }
                        ]
                    }
                },
            ),
            "AAPL",
        ),
        (lambda u: RuntimeError("fail"), "IE00B4L5Y983"),
        (lambda u: _Resp(404), "AAPL"),
        (lambda u: RuntimeError("fail"), "AAPL"),
        (lambda u: _Resp(200, {"chart": {"result": []}}), "AAPL"),
    ):
        assert await async_fetch_yahoo_daily_history(_Session(handler), q) is None


async def test_justetf_daily_history_paths() -> None:
    for handler, isin in (
        (lambda u: None, "BAD"),
        (lambda u: _Resp(403), "IE00B4L5Y983"),
        (lambda u: RuntimeError("err"), "IE00B4L5Y983"),
        (lambda u: _Resp(200, ["not-dict"]), "IE00B4L5Y983"),
        (
            lambda u: _Resp(200, {"series": [{"date": "2026-01-01", "value": 10}]}),
            "IE00B4L5Y983",
        ),
    ):
        assert await async_fetch_justetf_daily_history(_Session(handler), isin) is None

    payload = {
        "series": [
            "skip",
            {"date": "bad", "value": 10},
            {"date": "2026-01-01", "value": {"raw": "oops"}},
            {"date": "2026-01-02", "value": {"raw": -1}},
            {"date": "2026-01-03", "value": {"raw": 101.25}},
            {"date": "2026-01-04", "value": 102.5},
        ]
    }
    res = await async_fetch_justetf_daily_history(
        _Session(lambda u: _Resp(200, payload)), "IE00B4L5Y983", days=3
    )
    assert res == {
        "symbol": "IE00B4L5Y983",
        "name": "",
        "currency": "EUR",
        "source": "justetf",
        "daily_closes": {"2026-01-03": 101.25, "2026-01-04": 102.5},
    }


async def test_flow_trading212(mock_hass) -> None:
    flow = _Flow(mock_hass)
    assert (await flow.async_step_trading212())["type"] == "form"
    with (
        patch("custom_components.finance_hub.providers.flows.async_get_clientsession"),
        patch(
            "custom_components.finance_hub.providers.flows.Trading212Client"
        ) as cls_m,
    ):
        cls_m.return_value.verify = AsyncMock(return_value={"id": "42"})
        res = await flow.async_step_trading212(
            {"api_key": "k", "api_secret": "s", "environment": "demo"}
        )
        assert (
            res["type"] == "create_entry"
            and res["data"][CONF_CONNECTION_TYPE] == CONNECTION_TYPE_TRADING212
        )
        assert (
            await _Flow(
                mock_hass, MagicMock(entry_id="e1", data={})
            ).async_step_trading212({"api_key": "k", "api_secret": "s"})
        )["reason"] == "reauth_successful"
        cls_m.return_value.verify = AsyncMock(side_effect=Trading212AuthError("bad"))
        assert (await flow.async_step_trading212({"api_key": "k", "api_secret": "s"}))[
            "errors"
        ]["base"] == "invalid_auth"
        cls_m.return_value.verify = AsyncMock(side_effect=RuntimeError("down"))
        assert (await flow.async_step_trading212({"api_key": "k", "api_secret": "s"}))[
            "errors"
        ]["base"] == "cannot_connect"


async def test_flow_alpaca(mock_hass) -> None:
    flow = _Flow(mock_hass)
    assert (await flow.async_step_alpaca())["type"] == "form"
    with (
        patch("custom_components.finance_hub.providers.flows.async_get_clientsession"),
        patch("custom_components.finance_hub.providers.flows.AlpacaClient") as cls_m,
    ):
        cls_m.return_value.verify = AsyncMock(return_value={"id": "alp1"})
        res = await flow.async_step_alpaca(
            {"api_key_id": "id", "api_secret_key": "sec", "trading_mode": "paper"}
        )
        assert (
            res["type"] == "create_entry"
            and res["data"][CONF_CONNECTION_TYPE] == CONNECTION_TYPE_ALPACA
        )
        assert (
            await _Flow(mock_hass, MagicMock(entry_id="e2", data={})).async_step_alpaca(
                {"api_key_id": "id", "api_secret_key": "sec"}
            )
        )["type"] == "abort"
        cls_m.return_value.verify = AsyncMock(side_effect=AlpacaAuthError("bad"))
        assert (
            await flow.async_step_alpaca({"api_key_id": "id", "api_secret_key": "s"})
        )["errors"]["base"] == "invalid_auth"
        cls_m.return_value.verify = AsyncMock(side_effect=RuntimeError("down"))
        assert (
            await flow.async_step_alpaca({"api_key_id": "id", "api_secret_key": "s"})
        )["errors"]["base"] == "cannot_connect"


async def test_flow_finanzfluss_and_otp(mock_hass) -> None:
    flow = _Flow(mock_hass)
    assert (await flow.async_step_finanzfluss())["type"] == "form"
    assert (await flow.async_step_finanzfluss_otp())["step_id"] == "finanzfluss_otp"
    with (
        patch("custom_components.finance_hub.providers.flows.async_get_clientsession"),
        patch(
            "custom_components.finance_hub.providers.flows.FinanzflussClient"
        ) as cls_m,
    ):
        cls_m.return_value.login = AsyncMock(side_effect=FinanzflussOTPRequired("otp"))
        assert (
            await flow.async_step_finanzfluss({"email": "a@b.de", "password": "pw"})
        )["step_id"] == "finanzfluss_otp"
        cls_m.return_value.login = AsyncMock(return_value={"accessToken": "ff"})
        res = await flow.async_step_finanzfluss_otp({"otp_code": "123456"})
        assert (
            res["type"] == "create_entry"
            and res["data"][CONF_CONNECTION_TYPE] == CONNECTION_TYPE_FINANZFLUSS
        )
        assert (
            await _Flow(
                mock_hass, MagicMock(entry_id="e3", data={})
            ).async_step_finanzfluss({"email": "a@b.de", "password": "pw"})
        )["type"] == "abort"
        cls_m.return_value.login = AsyncMock(side_effect=FinanzflussAuthError("bad"))
        assert (
            await flow.async_step_finanzfluss({"email": "a@b.de", "password": "pw"})
        )["errors"]["base"] == "invalid_auth"
        cls_m.return_value.login = AsyncMock(side_effect=RuntimeError("down"))
        assert (
            await flow.async_step_finanzfluss({"email": "a@b.de", "password": "pw"})
        )["errors"]["base"] == "cannot_connect"


async def test_flow_moneymanager(mock_hass) -> None:
    flow = _Flow(mock_hass)
    assert (await flow.async_step_moneymanager())["type"] == "form"
    with (
        patch("custom_components.finance_hub.providers.flows.async_get_clientsession"),
        patch(
            "custom_components.finance_hub.providers.flows.MoneyManagerApiClient"
        ) as cls_m,
    ):
        cls_m.return_value.test_connection = AsyncMock(return_value=True)
        res = await flow.async_step_moneymanager({"host": "198.51.100.2", "port": 8888})
        assert (
            res["type"] == "create_entry"
            and res["data"][CONF_CONNECTION_TYPE] == CONNECTION_TYPE_MONEYMANAGER
        )
        assert (
            await _Flow(
                mock_hass, MagicMock(entry_id="e4", data={})
            ).async_step_moneymanager({"host": "198.51.100.2", "port": 8888})
        )["type"] == "abort"
        cls_m.return_value.test_connection = AsyncMock(return_value=False)
        assert (await flow.async_step_moneymanager({"host": "h", "port": 8888}))[
            "errors"
        ]["base"] == "cannot_connect"
        cls_m.return_value.test_connection = AsyncMock(
            side_effect=MoneyManagerAuthError("bad")
        )
        assert (await flow.async_step_moneymanager({"host": "h", "port": 8888}))[
            "errors"
        ]["base"] == "invalid_auth"
        cls_m.return_value.test_connection = AsyncMock(side_effect=RuntimeError("down"))
        assert (await flow.async_step_moneymanager({"host": "h", "port": 8888}))[
            "errors"
        ]["base"] == "cannot_connect"
