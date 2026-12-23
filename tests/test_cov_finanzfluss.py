"""Unit tests covering MoneyManagerApiClient and Finanzfluss provider."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.providers.finanzfluss import (
    FF_SENSOR_SPECS,
    FinanzflussAuthError,
    FinanzflussClient,
    FinanzflussCoordinator,
    FinanzflussOTPRequired,
    FinanzflussSensor,
)
from tests.conftest import MockConfigEntryAuthFailed, MockUpdateFailed


class _Resp:
    """Minimal async context manager mocking aiohttp.ClientResponse."""

    def __init__(self, status=200, text="", data=None, json_exc=None) -> None:
        self.status, self._text, self._data, self._json_exc = (
            status,
            text,
            data,
            json_exc,
        )

    async def text(self, encoding="utf-8", errors="replace") -> str:
        return self._text

    async def json(self, content_type=None):
        if self._json_exc is not None:
            raise self._json_exc
        return self._data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> bool:
        return False


class _Session:
    """Scripted mock aiohttp.ClientSession."""

    def __init__(self, fn) -> None:
        self._fn, self.closed = fn, False

    def _call(self, m, u, **kw):
        res = self._fn(m, u, **kw)
        if isinstance(res, Exception):
            raise res
        return res

    def get(self, u, **kw):
        return self._call("GET", u, **kw)

    def post(self, u, **kw):
        return self._call("POST", u, **kw)

    def request(self, method, url, **kw):
        return self._call(method, url, **kw)


async def test_ff_client_login_refresh_get_and_fetch_all() -> None:
    def _login(m, u, **k):
        em = k.get("json", {}).get("email")
        if em == "ok@test":
            return _Resp(201, data={"accessToken": "ff1"})
        if em == "nondict@test":
            return _Resp(201, data=["bad"])
        if em == "otp@test":
            return _Resp(401, data={"code": 40103})
        if em == "badotp@test":
            return _Resp(401, data={"code": 40104})
        if em == "unauth@test":
            return _Resp(403, json_exc=ValueError("no json"))
        return _Resp(500, data={})

    cli = FinanzflussClient(_Session(_login))
    assert cli._headers("a", "w")["WAPI-Authorization"] == "Bearer w"
    assert await cli.login("ok@test", "p", otp_code="123456") == {"accessToken": "ff1"}
    assert await cli.login("nondict@test", "p") == {}
    with pytest.raises(FinanzflussOTPRequired):
        await cli.login("otp@test", "p")
    with pytest.raises(FinanzflussAuthError, match="Invalid OTP"):
        await cli.login("badotp@test", "p")
    with pytest.raises(FinanzflussAuthError, match="Invalid Finanzfluss"):
        await cli.login("unauth@test", "p")
    with pytest.raises(MockUpdateFailed):
        await cli.login("err@test", "p")

    assert await FinanzflussClient(
        _Session(lambda m, u, **k: _Resp(201, data={"accessToken": "n"}))
    ).refresh_tokens("rt") == {"accessToken": "n"}
    with pytest.raises(FinanzflussAuthError):
        await FinanzflussClient(_Session(lambda m, u, **k: _Resp(401))).refresh_tokens(
            "rt"
        )
    with pytest.raises(FinanzflussAuthError):
        await FinanzflussClient(_Session(lambda m, u, **k: _Resp(401)))._get("/x", "t")
    assert (
        await FinanzflussClient(_Session(lambda m, u, **k: _Resp(404)))._get("/x", "t")
        is None
    )

    payloads = {
        "/v4/accounts": {
            "accounts": [
                {"isHidden": True, "balance": 999},
                {
                    "name": "Giro",
                    "currentBalance": {"amount": 1000},
                    "bank": {"name": "DKB"},
                    "type": "checking",
                },
                {"name": "Broker", "balance": 5000, "typeFromBank": "depot"},
            ]
        },
        "/v3/investments/breakdown": {
            "totalMarketValue": 6000,
            "breakdown": [{"amount": 6000, "tickerSymbol": "VWCE"}, "skip"],
        },
        "/v1/cashFlowAnalytics/summary": {
            "periods": [
                {
                    "date": "2026-01-01",
                    "income": 3000,
                    "expenses": -1500,
                    "savings": 1500,
                }
            ]
        },
        "/v3/exemptionOrders": {
            "exemptionOrders": [
                {"taxAllowance": {"taxAllowanceTotal": 1000, "taxAllowanceUsed": 250}}
            ]
        },
        "/v3/investments/performance": {
            "series": ["skip", {"date": "2026-01-01", "value": 7000}]
        },
    }
    res = await FinanzflussClient(
        _Session(
            lambda m, u, **k: next(
                (_Resp(200, data=v) for p, v in payloads.items() if p in u), _Resp(404)
            )
        )
    ).fetch_all("ff", "wp")
    assert (res["cash_total"], res["depot_total"], res["net_worth"]) == (
        1000.0,
        6000.0,
        7000.0,
    )
    assert (
        res["exemption_total"],
        res["exemption_used"],
        res["monthly_income"],
        res["monthly_expenses"],
    ) == (1000.0, 250.0, 3000.0, 1500.0)
    assert res["history_points"] == [{"date": "2026-01-01", "net_worth": 7000.0}]


async def test_ff_coordinator_and_sensor(mock_hass) -> None:
    entry = MagicMock(
        entry_id="ff_e1",
        data={
            "email": "u@test",
            "ff_access_token": "old",
            "wapi_access_token": "w",
            "refresh_token": "rt",
        },
        options={"keep_cached_on_unavailable": True},
    )
    tok_store = MagicMock(
        async_load=AsyncMock(return_value=None), async_save=AsyncMock()
    )
    data_store = MagicMock(
        async_load=AsyncMock(return_value={"net_worth": 50}), async_save=AsyncMock()
    )

    def _coord_init(
        self, hass, logger, *, name, update_interval=None, config_entry=None
    ):
        self.hass, self.logger, self.name, self.update_interval = (
            hass,
            logger,
            name,
            update_interval,
        )
        self.data, self.last_update_success, self._listeners = None, True, []

    with (
        patch(
            "custom_components.finance_hub.providers.finanzfluss.async_get_clientsession"
        ),
        patch(
            "custom_components.finance_hub.mariadb_kv.HubStore",
            side_effect=[tok_store, data_store],
        ),
        patch("tests.ha_test_mocks.MockDataUpdateCoordinator.__init__", _coord_init),
    ):
        coord = FinanzflussCoordinator(mock_hass, entry)

    await coord.async_load_cache()
    assert coord.data == {"net_worth": 50}

    coord.client = MagicMock(
        fetch_all=AsyncMock(
            side_effect=[FinanzflussAuthError("exp"), {"net_worth": 99}]
        ),
        refresh_tokens=AsyncMock(
            return_value={"accessToken": "new", "refreshToken": "rt2"}
        ),
    )
    assert await coord._async_update_data() == {"net_worth": 99, "stale": False}
    tok_store.async_save.assert_awaited_once()

    coord.data = {"net_worth": 99}
    coord.client.fetch_all = AsyncMock(side_effect=FinanzflussAuthError("exp"))
    coord.client.refresh_tokens = AsyncMock(side_effect=FinanzflussAuthError("dead"))
    assert (await coord._async_update_data())["stale"] is True
    entry.async_start_reauth.assert_called_once()

    coord.client.fetch_all = AsyncMock(side_effect=TimeoutError("t"))
    assert (await coord._async_update_data())["stale"] is True
    coord.client.fetch_all = AsyncMock(side_effect=MockUpdateFailed("boom"))
    assert (await coord._async_update_data())["stale"] is True

    entry.options = {"keep_cached_on_unavailable": False}
    coord.data = None
    coord.client.fetch_all = AsyncMock(side_effect=FinanzflussAuthError("exp"))
    with pytest.raises(MockConfigEntryAuthFailed):
        await coord._async_update_data()
    coord.client.fetch_all = AsyncMock(side_effect=TimeoutError("t"))
    with pytest.raises(MockUpdateFailed):
        await coord._async_update_data()
    coord.client.fetch_all = AsyncMock(side_effect=MockUpdateFailed("boom"))
    with pytest.raises(MockUpdateFailed):
        await coord._async_update_data()

    coord.data = {"net_worth": 1234.5}
    sensors = [
        FinanzflussSensor(coord, entry, "1.0.0", spec) for spec in FF_SENSOR_SPECS
    ]
    assert (
        sensors[0].native_value == 1234.5
        and sensors[0].unique_id == "ff_e1_ff_net_worth"
    )
    coord.data = None
    assert sensors[0].native_value is None
