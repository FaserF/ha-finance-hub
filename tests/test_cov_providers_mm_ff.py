"""Unit tests covering MoneyManagerApiClient and Finanzfluss provider."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from custom_components.finance_hub.providers.moneymanager import (
    MoneyManagerApiClient,
    MoneyManagerAuthError,
    MoneyManagerConnectionError,
)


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


def test_mm_base_url_and_session() -> None:
    assert (
        MoneyManagerApiClient("http://192.168.1.5/").base_url
        == "http://192.168.1.5:8888"
    )
    assert (
        MoneyManagerApiClient("https://mm.local/", port=9443, use_ssl=True).base_url
        == "https://mm.local:9443"
    )


async def test_mm_get_session_creates_when_none_or_closed() -> None:
    client = MoneyManagerApiClient("host")
    fake = MagicMock(closed=False)
    with patch(
        "custom_components.finance_hub.providers.moneymanager.aiohttp.ClientSession",
        return_value=fake,
    ) as cls:
        assert await client._get_session() is fake
        fake.closed = True
        await client._get_session()
        assert cls.call_count == 2


async def test_mm_login_paths() -> None:
    assert (
        await MoneyManagerApiClient(
            "host", session=_Session(lambda *a, **k: None)
        ).async_login()
        is True
    )

    c_ok = MoneyManagerApiClient(
        "host",
        passcode="1234",
        session=_Session(
            lambda m, u, **k: _Resp(200, "{success:true, conid:'abc123'}")
        ),
    )
    assert await c_ok.async_login() is True and c_ok._session_id == "abc123"

    c_fb = MoneyManagerApiClient(
        "host",
        passcode="1234",
        session=_Session(
            lambda m, u, **k: _Resp(
                200, "{success:false}" if "login" in u else "{initData:{}}"
            )
        ),
    )
    assert await c_fb.async_login() is True and c_fb._session_id is None

    with pytest.raises(MoneyManagerAuthError):
        await MoneyManagerApiClient(
            "host",
            passcode="bad",
            session=_Session(lambda m, u, **k: _Resp(200, "nope")),
        ).async_login()
    with pytest.raises(MoneyManagerConnectionError, match="HTTP error 500"):
        await MoneyManagerApiClient(
            "host", passcode="x", session=_Session(lambda m, u, **k: _Resp(500))
        ).async_login()
    with pytest.raises(MoneyManagerConnectionError, match="timed out"):
        await MoneyManagerApiClient(
            "host", passcode="x", session=_Session(lambda *a, **k: TimeoutError())
        ).async_login()
    with pytest.raises(MoneyManagerConnectionError, match="boom"):
        await MoneyManagerApiClient(
            "host",
            passcode="x",
            session=_Session(lambda *a, **k: aiohttp.ClientError("boom")),
        ).async_login()


async def test_mm_request_auth_retry_and_errors() -> None:
    calls = {"n": 0}

    def _retry(m, u, **k):
        calls["n"] += 1
        if "login" in u:
            return _Resp(200, "{success:true, conid:'s1'}")
        return _Resp(401) if calls["n"] == 1 else _Resp(200, "{initData:{mbid:1}}")

    assert "initData" in await MoneyManagerApiClient(
        "host", passcode="pw", session=_Session(_retry)
    ).request("moneyBook/getInitData")

    c_html = MoneyManagerApiClient(
        "host",
        passcode="pw",
        session=_Session(lambda m, u, **k: _Resp(200, "<script>login.js</script>")),
    )
    with patch.object(c_html, "async_login", new_callable=AsyncMock):
        with pytest.raises(MoneyManagerAuthError, match="auth required"):
            await c_html.request("moneyBook/getInitData")

    with pytest.raises(MoneyManagerAuthError):
        await MoneyManagerApiClient(
            "host", session=_Session(lambda m, u, **k: _Resp(403))
        ).request("x", retry_auth=False)
    with pytest.raises(MoneyManagerConnectionError, match="502"):
        await MoneyManagerApiClient(
            "host", session=_Session(lambda m, u, **k: _Resp(502))
        ).request("x")
    with pytest.raises(MoneyManagerConnectionError, match="timed out"):
        await MoneyManagerApiClient(
            "host", session=_Session(lambda *a, **k: TimeoutError())
        ).request("x")
    with pytest.raises(MoneyManagerConnectionError, match="Client error"):
        await MoneyManagerApiClient(
            "host", session=_Session(lambda *a, **k: aiohttp.ClientError("net"))
        ).request("x")


async def test_mm_test_connection() -> None:
    c = MoneyManagerApiClient("host", passcode="pw")
    with (
        patch.object(
            c,
            "request",
            new_callable=AsyncMock,
            side_effect=[MoneyManagerAuthError("no"), {"multiBooks": []}],
        ),
        patch.object(c, "async_login", new_callable=AsyncMock) as login_m,
    ):
        assert await c.test_connection() is True
        login_m.assert_awaited_once()

    c_no = MoneyManagerApiClient("host")
    with patch.object(
        c_no, "request", new_callable=AsyncMock, side_effect=MoneyManagerAuthError("no")
    ):
        with pytest.raises(MoneyManagerAuthError):
            await c_no.test_connection()


async def test_mm_fetch_all_data_and_summaries() -> None:
    page = {"n": 0}

    def _xml(m, u, **k):
        page["n"] += 1
        rows = (
            "".join(f"<row><mbCash>{i}</mbCash></row>" for i in range(5000))
            if page["n"] == 1
            else "<row><mbCash>99</mbCash></row>"
        )
        return _Resp(200, f"<root>{rows}</root>")

    c = MoneyManagerApiClient("host", session=_Session(_xml))

    async def _req(ep, params=None, **kw):
        if ep == "moneyBook/getInitData":
            return {
                "initData": {
                    "initStartDate": "2026-02-01",
                    "initEndDate": "2026-02-28",
                    "mbid": "2",
                }
            }
        if ep in ("moneyBook/getDashBoardData", "moneyBook/getEachAssetChartData"):
            raise MoneyManagerConnectionError("down")
        return {"summary": {"income": "1000", "outcome": "400"}}

    with patch.object(c, "request", side_effect=_req):
        out = await c.fetch_all_data(full_sync=False, since_date="2026-01-01")
    assert len(out["transactions"]) == 5001
    assert len(out["summary_current_year"]["monthly_breakdown"]) == 2
    assert len(out["summary_prev_year"]["monthly_breakdown"]) == 12
    assert out["summary_current_year"]["monthly_breakdown"][0]["savings_rate"] == 60.0

    # Bad date / XML parse error / non-200 XML / summary error
    for resp, sdate in ((_Resp(200, "<bad"), "bad"), (_Resp(500), "2026-01-01")):
        cx = MoneyManagerApiClient(
            "host", session=_Session(lambda m, u, _r=resp, **k: _r)
        )
        with patch.object(
            cx,
            "request",
            new_callable=AsyncMock,
            return_value={
                "initData": {"initStartDate": sdate, "initEndDate": "2026-01-31"}
            },
        ):
            assert (await cx.fetch_all_data())["transactions"] == []

    cs = MoneyManagerApiClient(
        "host", session=_Session(lambda m, u, **k: _Resp(200, "<root/>"))
    )

    async def _req_fail(ep, params=None, **kw):
        if ep == "moneyBook/getInitData":
            return {
                "initData": {"initStartDate": "2026-01-01", "initEndDate": "2026-01-31"}
            }
        raise MoneyManagerConnectionError("sum fail")

    with patch.object(cs, "request", side_effect=_req_fail):
        assert (await cs.fetch_all_data())["summary_data"] == {}


async def test_mm_create_entry() -> None:
    c = MoneyManagerApiClient(
        "host", session=_Session(lambda m, u, **k: _Resp(200, "{success: true}"))
    )
    c._session_id = "sid1"
    init = {
        "category_0": [{"mcid": "10", "mcname": "Salary"}],
        "category_1": [{"mcid": "20", "mcname": "Food"}],
        "assetNames": [{"assetId": "5", "assetName": "Cash"}],
    }
    with patch.object(c, "request", new_callable=AsyncMock, return_value=init):
        assert (
            await c.create_entry(
                date="2026-02-01",
                amount=100,
                category="Salary",
                account="Cash",
                entry_type="Income",
            )
            is True
        )
        assert (
            await c.create_entry(
                date="2026-02-01",
                amount=20,
                category="Food",
                account="Cash",
                entry_type="Transfer",
            )
            is True
        )
    c_fail = MoneyManagerApiClient(
        "host", session=_Session(lambda m, u, **k: _Resp(500))
    )
    with patch.object(c_fail, "request", new_callable=AsyncMock, return_value={}):
        assert (
            await c_fail.create_entry(
                date="2026-02-01", amount=1, category="X", account="A"
            )
            is False
        )
