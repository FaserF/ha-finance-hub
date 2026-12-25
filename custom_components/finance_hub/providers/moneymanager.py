"""Native MoneyManager PC Manager provider & coordinator for Finance & Banking Hub."""

from __future__ import annotations

import asyncio
import calendar
import datetime as dt_mod
import logging
import re
import xml.etree.ElementTree as _STDLIB_ET
from typing import Any

import aiohttp

from .moneymanager_coordinator import MoneyManagerCoordinator
from .moneymanager_helpers import (
    CONNECTION_TYPE_MONEYMANAGER,
    DEFAULT_MM_HOST,
    DEFAULT_MM_PORT,
    MM_STORAGE_PREFIX,
    MoneyManagerAuthError,
    MoneyManagerConnectionError,
    MoneyManagerResponseError,
    extract_moneymanager_accounts,
    extract_moneymanager_transactions,
    parse_js_object,
    safe_float,
)

_LOGGER = logging.getLogger(__name__)
_DEFUSED_ET: Any = None
_DEFUSED_EXC: type[BaseException] = ValueError
try:
    from defusedxml import ElementTree as _defused_et
    from defusedxml.common import DefusedXmlException as _defused_exc
except ImportError as _exc:
    _LOGGER.debug("defusedxml not installed; using stdlib ElementTree with DTD/ENTITY guard: %s", _exc)
else:
    _DEFUSED_ET = _defused_et
    _DEFUSED_EXC = _defused_exc

_UNSAFE_XML_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_PARSE_ERRORS: tuple[type[BaseException], ...] = (
    _STDLIB_ET.ParseError,
    _DEFUSED_EXC,
    ValueError,
)


def _safe_xml_fromstring(xml_text: str) -> Any:
    """Parse XML safely via defusedxml (or reject DTD/ENTITY declarations if absent)."""
    if _UNSAFE_XML_RE.search(xml_text):
        raise ValueError("Unsafe XML declaration rejected")
    if _DEFUSED_ET is not None:
        return _DEFUSED_ET.fromstring(xml_text)
    return _STDLIB_ET.fromstring(xml_text)  # noqa: S314 - DTD/ENTITY rejected above when defusedxml is unavailable


_LOGGER = logging.getLogger(__name__)

__all__ = [
    "CONNECTION_TYPE_MONEYMANAGER",
    "DEFAULT_MM_HOST",
    "DEFAULT_MM_PORT",
    "MM_STORAGE_PREFIX",
    "MoneyManagerApiClient",
    "MoneyManagerAuthError",
    "MoneyManagerConnectionError",
    "MoneyManagerCoordinator",
    "MoneyManagerResponseError",
    "extract_moneymanager_accounts",
    "extract_moneymanager_transactions",
    "parse_js_object",
    "safe_float",
]


class MoneyManagerApiClient:
    """Async client for MoneyManager PC Manager HTTP API."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_MM_PORT,
        passcode: str | None = None,
        use_ssl: bool = False,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        """Initialize the MoneyManager API client."""
        clean_host = host.strip().rstrip("/")
        if clean_host.startswith("http://"):
            clean_host = clean_host[7:]
        elif clean_host.startswith("https://"):
            clean_host = clean_host[8:]
        self._host = clean_host
        self._port = int(port)
        self._passcode = passcode.strip() if passcode else None
        self._use_ssl = use_ssl
        self._session = session
        self._session_id: str | None = None

    @property
    def base_url(self) -> str:
        """Return base HTTP(S) URL."""
        proto = "https" if self._use_ssl else "http"
        return f"{proto}://{self._host}:{self._port}"

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def async_login(self, timeout: int = 5) -> bool:
        """Authenticate using the configured passcode."""
        if not self._passcode:
            return True
        session = await self._get_session()
        headers = {
            "User-Agent": "HomeAssistant-FinanceHub/1.0",
            "Accept": "text/javascript, application/json, text/html, */*",
        }
        try:
            async with asyncio.timeout(timeout):
                async with session.post(
                    f"{self.base_url}/moneyBook/login",
                    data={"pwd": self._passcode},
                    headers=headers,
                ) as resp:
                    if resp.status != 200:
                        raise MoneyManagerConnectionError(
                            f"HTTP error {resp.status} during login"
                        )
                    text = await resp.text(encoding="utf-8", errors="replace")
                    match = re.search(r"conid:\s*['\"]([^'\"]*)['\"]", text)
                    if "success:true" in text.lower().replace(" ", "") and match:
                        self._session_id = match.group(1)
                        return True
                    async with session.get(
                        f"{self.base_url}/moneyBook/getInitData",
                        headers=headers,
                    ) as test_resp:
                        test_text = await test_resp.text(
                            encoding="utf-8", errors="replace"
                        )
                        if any(
                            k in test_text
                            for k in ("initData", "multiBooks", "assetNames")
                        ):
                            self._session_id = None
                            return True
                    self._session_id = None
                    raise MoneyManagerAuthError("Invalid MoneyManager passcode")
        except TimeoutError as err:
            raise MoneyManagerConnectionError("Login request timed out") from err
        except aiohttp.ClientError as err:
            raise MoneyManagerConnectionError(f"Login connection error: {err}") from err

    async def request(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
        method: str = "GET",
        timeout: int = 5,
        retry_auth: bool = True,
    ) -> dict[str, Any]:
        """Perform an API request and parse loose JS/JSON response."""
        session = await self._get_session()
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        headers = {
            "User-Agent": "HomeAssistant-FinanceHub/1.0",
            "Accept": "text/javascript, application/json, text/html, */*",
        }
        cookies = {"sessionid": self._session_id} if self._session_id else {}
        try:
            async with asyncio.timeout(timeout):
                async with session.request(
                    method=method,
                    url=url,
                    params=params,
                    headers=headers,
                    cookies=cookies,
                ) as resp:
                    if resp.status in (401, 403):
                        if retry_auth and self._passcode:
                            await self.async_login(timeout=timeout)
                            return await self.request(
                                endpoint, params, method, timeout, retry_auth=False
                            )
                        raise MoneyManagerAuthError("Invalid MoneyManager passcode")
                    if resp.status != 200:
                        raise MoneyManagerConnectionError(
                            f"HTTP error {resp.status} on {url}"
                        )
                    text = await resp.text(encoding="utf-8", errors="replace")
                    if "login.js" in text or (
                        "password" in text.lower()
                        and "initdata" not in text.lower()
                        and "summary" not in text.lower()
                    ):
                        if retry_auth and self._passcode:
                            await self.async_login(timeout=timeout)
                            return await self.request(
                                endpoint, params, method, timeout, retry_auth=False
                            )
                        raise MoneyManagerAuthError("MoneyManager auth required")
                    return parse_js_object(text)
        except TimeoutError as err:
            raise MoneyManagerConnectionError("Connection timed out") from err
        except aiohttp.ClientError as err:
            raise MoneyManagerConnectionError(f"Client error: {err}") from err

    async def test_connection(self) -> bool:
        """Verify reachability and credentials."""
        try:
            data = await self.request(
                "moneyBook/getInitData", timeout=5, retry_auth=False
            )
            return any(k in data for k in ("initData", "multiBooks", "assetNames"))
        except MoneyManagerAuthError:
            if self._passcode:
                await self.async_login(timeout=5)
                data = await self.request(
                    "moneyBook/getInitData", timeout=5, retry_auth=False
                )
                return any(k in data for k in ("initData", "multiBooks", "assetNames"))
            raise

    async def _fetch_summaries(
        self, start_date: str, end_date: str, mbid: str
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        """Fetch current/prev month and current/prev year period summaries."""
        dt_start = dt_mod.date.fromisoformat(start_date)
        last_of_prev = dt_start.replace(day=1) - dt_mod.timedelta(days=1)
        first_of_prev = last_of_prev.replace(day=1)

        async def _get_summary(s: str, e: str) -> dict[str, Any]:
            try:
                return await self.request(
                    "moneyBook/getSummaryDataByPeriod",
                    params={"startDate": s, "endDate": e, "mbid": mbid},
                )
            except (MoneyManagerConnectionError, MoneyManagerResponseError):
                return {}

        s_cur, s_prev_m, s_cur_y, s_prev_y = await asyncio.gather(
            _get_summary(start_date, end_date),
            _get_summary(first_of_prev.isoformat(), last_of_prev.isoformat()),
            _get_summary(f"{dt_start.year}-01-01", f"{dt_start.year}-12-31"),
            _get_summary(f"{dt_start.year - 1}-01-01", f"{dt_start.year - 1}-12-31"),
        )
        sem = asyncio.Semaphore(4)

        async def _lim(s: str, e: str) -> dict[str, Any]:
            async with sem:
                return await _get_summary(s, e)

        cur_res, prev_res = await asyncio.gather(
            asyncio.gather(
                *[
                    _lim(
                        f"{dt_start.year}-{m:02d}-01",
                        f"{dt_start.year}-{m:02d}-{calendar.monthrange(dt_start.year, m)[1]:02d}",
                    )
                    for m in range(1, dt_start.month + 1)
                ]
            ),
            asyncio.gather(
                *[
                    _lim(
                        f"{dt_start.year - 1}-{m:02d}-01",
                        f"{dt_start.year - 1}-{m:02d}-{calendar.monthrange(dt_start.year - 1, m)[1]:02d}",
                    )
                    for m in range(1, 13)
                ]
            ),
        )

        def _build_months(
            results: list[dict[str, Any]], year_val: int
        ) -> list[dict[str, Any]]:
            out = []
            for idx, res in enumerate(results, start=1):
                sd = res.get("summary", {})
                inc = safe_float(sd.get("income")) or 0.0
                out_v = safe_float(sd.get("outcome")) or 0.0
                net = (
                    safe_float(sd.get("sum"))
                    if sd.get("sum") is not None
                    else round(inc - out_v, 2)
                )
                rate = round(((inc - out_v) / inc) * 100, 2) if inc > 0 else 0.0
                out.append(
                    {
                        "month": f"{year_val}-{idx:02d}",
                        "month_name": dt_mod.date(year_val, idx, 1).strftime("%B"),
                        "income": inc,
                        "outcome": out_v,
                        "balance": net,
                        "savings_rate": rate,
                    }
                )
            return out

        if s_cur_y:
            s_cur_y["monthly_breakdown"] = _build_months(list(cur_res), dt_start.year)
        if s_prev_y:
            s_prev_y["monthly_breakdown"] = _build_months(
                list(prev_res), dt_start.year - 1
            )
        return s_cur, s_prev_m, s_cur_y, s_prev_y

    async def fetch_all_data(
        self, *, full_sync: bool = False, since_date: str | None = None
    ) -> dict[str, Any]:
        """Fetch initData, dashboard, period summaries, asset chart, and transactions."""
        init_data = await self.request("moneyBook/getInitData")
        init_inner = init_data.get("initData") or {}
        start_date = init_inner.get("initStartDate")
        end_date = init_inner.get("initEndDate")
        mbid = str(init_inner.get("mbid", "1"))

        dashboard_data: dict[str, Any] = {}
        try:
            dashboard_data = await self.request("moneyBook/getDashBoardData")
        except (MoneyManagerConnectionError, MoneyManagerResponseError) as err:
            _LOGGER.debug("MoneyManager dashboard fetch failed: %s", err)

        summary_data: dict[str, Any] = {}
        summary_prev_month: dict[str, Any] = {}
        summary_current_year: dict[str, Any] = {}
        summary_prev_year: dict[str, Any] = {}
        if start_date and end_date:
            try:
                (
                    summary_data,
                    summary_prev_month,
                    summary_current_year,
                    summary_prev_year,
                ) = await self._fetch_summaries(start_date, end_date, mbid)
            except ValueError as err:
                _LOGGER.debug("MoneyManager period summary error: %s", err)

        asset_chart_data: dict[str, Any] = {}
        try:
            asset_chart_data = await self.request("moneyBook/getEachAssetChartData")
        except (MoneyManagerConnectionError, MoneyManagerResponseError) as _exc:
            logging.getLogger(__name__).debug(
                "Ignored exception in moneymanager.py: %s", _exc
            )

        transactions: list[dict[str, Any]] = []
        if start_date and end_date:
            try:
                session = await self._get_session()
                cookies = {"sessionid": self._session_id} if self._session_id else {}
                hist_start = (
                    "2015-01-01" if (full_sync or not since_date) else since_date
                )
                offset = 0
                while offset < 25000:
                    async with asyncio.timeout(10):
                        async with session.get(
                            f"{self.base_url}/moneyBook/getDataByPeriod",
                            params={
                                "startDate": hist_start,
                                "endDate": end_date,
                                "mbid": mbid,
                                "start": str(offset),
                                "limit": "5000",
                            },
                            headers={"User-Agent": "HomeAssistant-FinanceHub/1.0"},
                            cookies=cookies,
                        ) as resp:
                            if resp.status != 200:
                                break
                            xml_text = await resp.text(
                                encoding="utf-8", errors="replace"
                            )
                            root = _safe_xml_fromstring(xml_text)
                            batch = [
                                {child.tag: child.text for child in row}
                                for row in root.findall("row")
                            ]
                            transactions.extend(batch)
                            if len(batch) < 5000:
                                break
                            offset += 5000
            except (TimeoutError, aiohttp.ClientError, *_XML_PARSE_ERRORS) as err:
                _LOGGER.debug("MoneyManager XML transactions failed: %s", err)

        return {
            "init_data": init_data,
            "dashboard_data": dashboard_data,
            "summary_data": summary_data,
            "summary_prev_month": summary_prev_month,
            "summary_current_year": summary_current_year,
            "summary_prev_year": summary_prev_year,
            "asset_chart_data": asset_chart_data,
            "transactions": transactions,
        }

    async def create_entry(
        self,
        *,
        date: str,
        amount: float,
        category: str,
        account: str,
        entry_type: str = "Expense",
        note: str = "",
        detail: str = "",
        mbid: str = "1",
    ) -> bool:
        """Create a new transaction entry in MoneyManager PC Manager."""
        init_data = await self.request("moneyBook/getInitData")
        low = entry_type.lower()
        in_out_code = "0" if low == "income" else ("2" if low == "transfer" else "1")
        entry_type_str = (
            "Income"
            if in_out_code == "0"
            else ("Transfer" if in_out_code == "2" else "Expense")
        )
        cat_list = init_data.get(
            "category_0" if in_out_code == "0" else "category_1", []
        )
        mcid = ""
        mb_cat = category
        for c in cat_list:
            if str(c.get("mcname", "")).lower() == category.lower():
                mcid = str(c.get("mcid", ""))
                mb_cat = str(c.get("mcname", category))
                break
        asset_list = init_data.get("assetNames", [])
        asset_id = str(asset_list[0].get("assetId", "")) if asset_list else ""
        pay_type = (
            str(asset_list[0].get("assetName", account)) if asset_list else account
        )
        for a in asset_list:
            if str(a.get("assetName", "")).lower() == account.lower():
                asset_id = str(a.get("assetId", ""))
                pay_type = str(a.get("assetName", account))
                break
        session = await self._get_session()
        cookies = {"sessionid": self._session_id} if self._session_id else {}
        async with asyncio.timeout(6):
            async with session.post(
                f"{self.base_url}/moneyBook/create",
                data={
                    "mbDate": date,
                    "assetId": asset_id,
                    "payType": pay_type,
                    "mcid": mcid,
                    "mbCategory": mb_cat,
                    "mbContent": note,
                    "mbCash": str(amount),
                    "inOutCode": in_out_code,
                    "inOutType": entry_type_str,
                    "mbDetailContent": detail,
                    "mbid": mbid,
                },
                headers={"User-Agent": "HomeAssistant-FinanceHub/1.0"},
                cookies=cookies,
            ) as resp:
                if resp.status != 200:
                    return False
                text = await resp.text(encoding="utf-8", errors="replace")
                return "success:true" in text.lower().replace(" ", "")
