"""Native MoneyManager PC Manager provider & coordinator for Finance & Banking Hub."""

from __future__ import annotations

import ast
import asyncio
import calendar
import datetime as dt_mod
import json
import logging
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

CONNECTION_TYPE_MONEYMANAGER = "native_moneymanager"
DEFAULT_MM_HOST = "127.0.0.1"
DEFAULT_MM_PORT = 8888
MM_STORAGE_PREFIX = "finance_hub_mm"


class MoneyManagerAuthError(Exception):
    """Exception indicating MoneyManager authentication failure."""


class MoneyManagerConnectionError(Exception):
    """Exception indicating MoneyManager connection failure."""


class MoneyManagerResponseError(Exception):
    """Exception indicating invalid MoneyManager response payload."""


def safe_float(val: Any) -> float | None:
    """Safely convert string or numeric value to rounded float."""
    if val is None:
        return None
    try:
        return round(float(str(val).replace(",", "").strip()), 2)
    except (ValueError, TypeError):
        return None


def parse_js_object(js_text: str) -> dict[str, Any]:
    """Parse JavaScript object notation / loose JSON returned by MoneyManager."""
    cleaned = js_text.strip()
    if not cleaned:
        return {}
    try:
        val = json.loads(cleaned)
        if isinstance(val, dict):
            return val
    except ValueError:
        pass

    try:
        normalized = re.sub(r"([{\[,]\s*)([a-zA-Z_0-9]+)\s*:", r'\1"\2":', cleaned)
        normalized = re.sub(r"'([^']*)'", r'"\1"', normalized)
        normalized = normalized.replace("':null'", ":null").replace('":null"', ":null")
        val = json.loads(normalized)
        if isinstance(val, dict):
            return val
    except ValueError as err:
        _LOGGER.debug("MoneyManager regex JSON normalization failed: %s", err)

    try:
        py_repr = re.sub(r"([{\[,]\s*)([a-zA-Z_0-9]+)\s*:", r'\1"\2":', cleaned)
        py_repr = (
            py_repr.replace(":true", ":True")
            .replace(":false", ":False")
            .replace(":null", ":None")
        )
        result = ast.literal_eval(py_repr)
        if isinstance(result, dict):
            return result
    except (ValueError, SyntaxError) as err:
        raise MoneyManagerResponseError(
            f"Failed to parse MoneyManager response: {err}"
        ) from err

    raise MoneyManagerResponseError("Response was not a valid dictionary structure")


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

                (
                    summary_data,
                    summary_prev_month,
                    summary_current_year,
                    summary_prev_year,
                ) = await asyncio.gather(
                    _get_summary(start_date, end_date),
                    _get_summary(first_of_prev.isoformat(), last_of_prev.isoformat()),
                    _get_summary(f"{dt_start.year}-01-01", f"{dt_start.year}-12-31"),
                    _get_summary(
                        f"{dt_start.year - 1}-01-01", f"{dt_start.year - 1}-12-31"
                    ),
                )
                sem = asyncio.Semaphore(4)

                async def _lim(s: str, e: str) -> dict[str, Any]:
                    async with sem:
                        return await _get_summary(s, e)

                cur_tasks = [
                    _lim(
                        f"{dt_start.year}-{m:02d}-01",
                        f"{dt_start.year}-{m:02d}-{calendar.monthrange(dt_start.year, m)[1]:02d}",
                    )
                    for m in range(1, dt_start.month + 1)
                ]
                prev_tasks = [
                    _lim(
                        f"{dt_start.year - 1}-{m:02d}-01",
                        f"{dt_start.year - 1}-{m:02d}-{calendar.monthrange(dt_start.year - 1, m)[1]:02d}",
                    )
                    for m in range(1, 13)
                ]
                cur_res, prev_res = await asyncio.gather(
                    asyncio.gather(*cur_tasks), asyncio.gather(*prev_tasks)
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
                                "month_name": dt_mod.date(year_val, idx, 1).strftime(
                                    "%B"
                                ),
                                "income": inc,
                                "outcome": out_v,
                                "balance": net,
                                "savings_rate": rate,
                            }
                        )
                    return out

                if summary_current_year:
                    summary_current_year["monthly_breakdown"] = _build_months(
                        list(cur_res), dt_start.year
                    )
                if summary_prev_year:
                    summary_prev_year["monthly_breakdown"] = _build_months(
                        list(prev_res), dt_start.year - 1
                    )
            except ValueError as err:
                _LOGGER.debug("MoneyManager period summary error: %s", err)

        asset_chart_data: dict[str, Any] = {}
        try:
            asset_chart_data = await self.request("moneyBook/getEachAssetChartData")
        except (MoneyManagerConnectionError, MoneyManagerResponseError):
            pass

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
                            root = ET.fromstring(xml_text)
                            batch = [
                                {child.tag: child.text for child in row}
                                for row in root.findall("row")
                            ]
                            transactions.extend(batch)
                            if len(batch) < 5000:
                                break
                            offset += 5000
            except (TimeoutError, aiohttp.ClientError, ET.ParseError) as err:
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


class MoneyManagerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """MoneyManager coordinator with persistent cache fallback (supplemental source)."""

    connection_type = CONNECTION_TYPE_MONEYMANAGER

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize MoneyManager coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=f"finance_hub_moneymanager_{entry.entry_id}",
            update_interval=None,
        )
        self.entry = entry
        self.config_entry = entry
        host = str(
            entry.options.get("host") or entry.data.get("host") or DEFAULT_MM_HOST
        )
        port = int(
            entry.options.get("port") or entry.data.get("port") or DEFAULT_MM_PORT
        )
        passcode = str(
            entry.options.get("passcode") or entry.data.get("passcode") or ""
        )
        use_ssl = bool(
            entry.options.get("use_ssl")
            if "use_ssl" in entry.options
            else entry.data.get("use_ssl", False)
        )
        self.client = MoneyManagerApiClient(
            host=host,
            port=port,
            passcode=passcode or None,
            use_ssl=use_ssl,
            session=async_get_clientsession(hass),
        )
        from ..mariadb_kv import HubStore

        self._store = HubStore(hass, 1, f"{MM_STORAGE_PREFIX}_{entry.entry_id}")
        self.server_available: bool = False
        self.last_sync: datetime | None = None
        self._cached_data: dict[str, Any] = {}
        self._force_full_sync: bool = False

    async def async_load_cache(self) -> None:
        """Load cached MoneyManager snapshot from persistent storage (or legacy store)."""
        stored = await self._store.async_load()
        if not isinstance(stored, dict):
            legacy_id = str(self.entry.data.get("migrated_from_traderepublic") or "")
            if legacy_id:
                legacy_store = Store[dict[str, Any]](
                    self.hass, 1, f"moneymanager.storage_{legacy_id}"
                )
                stored = await legacy_store.async_load()
                if isinstance(stored, dict):
                    await self._store.async_save(stored)
        if isinstance(stored, dict):
            self._cached_data = stored.get("data") or {}
            last_sync_str = stored.get("last_sync")
            if last_sync_str:
                try:
                    self.last_sync = datetime.fromisoformat(str(last_sync_str))
                except ValueError:
                    self.last_sync = None
            if self._cached_data and not getattr(self, "data", None):
                self.async_set_updated_data(self._cached_data)

    async def async_save_cache(self) -> None:
        """Persist MoneyManager snapshot to storage."""
        if self._cached_data:
            await self._store.async_save(
                {
                    "data": self._cached_data,
                    "last_sync": self.last_sync.isoformat() if self.last_sync else None,
                }
            )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch from local MoneyManager server (full once, then 3d delta) or fall back to cache."""
        full_sync = self._force_full_sync or not bool(
            self._cached_data.get("initial_full_sync_done")
        )
        since_date: str | None = None
        if not full_sync:
            last_raw = str(self._cached_data.get("last_tx_date") or "")[:10]
            try:
                since_date = (
                    datetime.fromisoformat(last_raw).date() - timedelta(days=3)
                ).isoformat()
            except ValueError:
                full_sync = True
        try:
            data = await self.client.fetch_all_data(
                full_sync=full_sync, since_date=since_date
            )
            self.server_available = True
            self.last_sync = datetime.now(UTC)
            max_dt = max(
                (
                    str(t.get("mbDate") or "")[:10]
                    for t in (data.get("transactions") or [])
                    if isinstance(t, dict) and t.get("mbDate")
                ),
                default=str(self._cached_data.get("last_tx_date") or ""),
            )
            data["initial_full_sync_done"] = True
            if max_dt:
                data["last_tx_date"] = max_dt
            self._force_full_sync = False
            self._cached_data = data
            await self.async_save_cache()
            return data
        except (
            MoneyManagerConnectionError,
            MoneyManagerAuthError,
            MoneyManagerResponseError,
        ) as err:
            self.server_available = False
            _LOGGER.debug(
                "MoneyManager server unreachable (%s); using cached supplemental data",
                err,
            )
            return self._cached_data or self.data or {}


def extract_moneymanager_accounts(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract normalized cash/debt accounts from MoneyManager dashboard data."""
    dashboard = data.get("dashboard_data") or {}
    out: list[dict[str, Any]] = []
    for item in dashboard.get("assetRatio") or []:
        name = str(item.get("assetName") or "").strip()
        bal = safe_float(item.get("assetMoney"))
        if not name or bal is None:
            continue
        out.append(
            {
                "name": name,
                "broker": "MoneyManager",
                "balance": bal,
                "currency": "EUR",
                "provider": "moneymanager",
                "account_category": "girokonto",
            }
        )
    return out


def extract_moneymanager_transactions(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize MoneyManager transactions into finance_hub ledger format."""
    txs: list[dict[str, Any]] = []
    for raw in data.get("transactions") or []:
        if not isinstance(raw, dict):
            continue
        date_str = str(raw.get("mbDate") or "")[:10]
        raw_amt = safe_float(raw.get("mbCash"))
        if not date_str or raw_amt is None:
            continue
        in_out = str(raw.get("inOutType") or "").lower()
        code = str(raw.get("inOutCode") or "")
        is_transfer = in_out == "transfer" or code == "2"
        is_income = in_out == "income" or code == "0"
        amount = abs(raw_amt) if is_income else -abs(raw_amt)
        note = str(raw.get("mbContent") or "").strip()
        detail = str(raw.get("mbDetailContent") or "").strip()
        cat = str(raw.get("mbCategory") or "").strip()
        pay_type = str(raw.get("payType") or "").strip()
        currency = str(raw.get("currency") or "EUR").strip() or "EUR"
        book = str(raw.get("mbid") or raw.get("assetId") or "").strip()
        purpose = f"{note} ({detail})".strip(" ()") if detail else note
        txs.append(
            {
                "id": f"mm_{raw.get('id') or f'{date_str}_{amount}_{note[:16]}'}",
                "date": date_str,
                "amount": round(amount, 2),
                "currency": currency,
                "applicant_name": note or pay_type or "MoneyManager",
                "purpose": purpose or cat,
                "account_id": f"mm:{pay_type or 'cash'}",
                "source": "moneymanager",
                "mm_category": cat,
                "payment_method": pay_type or "Bargeld",
                "note": note,
                "detail": detail,
                "book": book,
                "is_internal": is_transfer,
            }
        )
    return txs
