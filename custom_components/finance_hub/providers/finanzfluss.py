"""Native Finanzfluss Copilot provider client, coordinator & sensors."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)

try:
    from homeassistant.helpers.update_coordinator import UpdateFailedUnreachable  # type: ignore[attr-defined]
except ImportError:
    UpdateFailedUnreachable = UpdateFailed

from ..const import DOMAIN
from ..helpers import get_bank_device_info

_LOGGER = logging.getLogger(__name__)

FF_BASE = "https://hippoverse.finanzfluss.de/api"


class FinanzflussAuthError(Exception):
    """Invalid or expired Finanzfluss credentials."""


class FinanzflussOTPRequired(Exception):
    """Finanzfluss 2FA OTP required."""


class FinanzflussClient:
    """Async Finanzfluss Hippoverse REST client."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    def _headers(self, ff_tok: str, wapi_tok: str = "") -> dict[str, str]:
        h = {"Authorization": f"Bearer {ff_tok}", "Accept": "application/json"}
        if wapi_tok:
            h["WAPI-Authorization"] = f"Bearer {wapi_tok}"
        return h

    async def login(
        self, email: str, password: str, otp_code: str | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"email": email, "password": password}
        if otp_code:
            payload["otpCode"] = otp_code
        async with self._session.post(
            f"{FF_BASE}/v3/auth/login",
            json=payload,
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            if resp.status == 201:
                data = await resp.json()
                return data if isinstance(data, dict) else {}
            data = {}
            with contextlib.suppress(Exception):
                data = await resp.json()
            code = data.get("code") if isinstance(data, dict) else None
            if code == 40103:
                raise FinanzflussOTPRequired("OTP required")
            if code == 40104:
                raise FinanzflussAuthError("Invalid OTP code")
            if resp.status in (401, 403):
                raise FinanzflussAuthError("Invalid Finanzfluss credentials")
            raise UpdateFailed(f"Finanzfluss login HTTP {resp.status}")

    async def refresh_tokens(self, refresh_token: str) -> dict[str, Any]:
        async with self._session.post(
            f"{FF_BASE}/v2/auth/refreshAuth?refresh_token={refresh_token}",
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            if resp.status == 201:
                data = await resp.json()
                return data if isinstance(data, dict) else {}
            raise FinanzflussAuthError(f"Finanzfluss refresh rejected ({resp.status})")

    async def _get(self, path: str, ff_tok: str, wapi_tok: str = "") -> Any:
        async with self._session.get(
            f"{FF_BASE}{path}",
            headers=self._headers(ff_tok, wapi_tok),
            timeout=aiohttp.ClientTimeout(total=25),
        ) as resp:
            if resp.status in (401, 403):
                raise FinanzflussAuthError(f"Finanzfluss auth expired ({resp.status})")
            if resp.status == 429 or resp.status >= 500:
                raise UpdateFailed(f"Finanzfluss HTTP {resp.status} on {path}")
            if resp.status >= 400:
                return None
            return await resp.json()

    async def fetch_all(self, ff_tok: str, wapi_tok: str) -> dict[str, Any]:
        acc_raw, inv_raw, cf_raw, ex_raw, perf_raw, wealth_raw = await asyncio.gather(
            self._get("/v4/accounts", ff_tok, wapi_tok),
            self._get("/v3/investments/breakdown", ff_tok, wapi_tok),
            self._get(
                "/v1/cashFlowAnalytics/summary?granularity=month", ff_tok, wapi_tok
            ),
            self._get("/v3/exemptionOrders", ff_tok, wapi_tok),
            self._get("/v3/investments/performance?timeframe=max", ff_tok, wapi_tok),
            self._get("/v1/wealth/history", ff_tok, wapi_tok),
        )
        if acc_raw is None or inv_raw is None:
            raise UpdateFailed(
                "Finanzfluss required endpoint (/v4/accounts or /v3/investments/breakdown) returned empty response"
            )

        history_points: list[dict[str, Any]] = []
        for raw_hist in (wealth_raw, perf_raw):
            if not isinstance(raw_hist, (dict, list)):
                continue
            pts = (
                raw_hist
                if isinstance(raw_hist, list)
                else (
                    raw_hist.get("history")
                    or raw_hist.get("wealthHistory")
                    or raw_hist.get("series")
                    or raw_hist.get("chart")
                    or raw_hist.get("items")
                    or raw_hist.get("data")
                    or raw_hist.get("points")
                    or raw_hist.get("values")
                    or []
                )
            )
            if isinstance(pts, list) and pts:
                for pt in pts:
                    if not isinstance(pt, dict):
                        continue
                    dt = str(
                        pt.get("date") or pt.get("timestamp") or pt.get("day") or ""
                    )[:10]
                    val = (
                        pt.get("netWorth")
                        if pt.get("netWorth") is not None
                        else pt.get("totalValue")
                        if pt.get("totalValue") is not None
                        else pt.get("wealth")
                        if pt.get("wealth") is not None
                        else pt.get("value")
                    )
                    if dt and val is not None:
                        history_points.append(
                            {"date": dt, "net_worth": round(float(val), 2)}
                        )
                if history_points:
                    break

        raw_accounts = (
            acc_raw
            if isinstance(acc_raw, list)
            else (acc_raw.get("accounts", []) if isinstance(acc_raw, dict) else [])
        )
        accounts: list[dict[str, Any]] = []
        cash_total = 0.0
        depot_total = 0.0
        for item in raw_accounts:
            if not isinstance(item, dict) or item.get("isHidden"):
                continue
            bal = float(
                item.get("balance")
                or (item.get("currentBalance") or {}).get("amount", 0.0)
                or 0.0
            )
            atype = str(
                item.get("type") or item.get("accountType") or "checking"
            ).lower()
            type_from_bank = str(item.get("typeFromBank") or "").lower()
            is_depot = (
                "depot" in atype
                or type_from_bank == "depot"
                or atype in ("securities", "investment", "brokerage")
            )
            if is_depot:
                depot_total += bal
            else:
                cash_total += bal
            accounts.append(
                {
                    "name": str(
                        item.get("name") or item.get("accountName") or "Account"
                    ),
                    "bank_name": str(
                        (item.get("bank") or {}).get("name")
                        or item.get("bankName")
                        or item.get("institutionName")
                        or "Finanzfluss"
                    ),
                    "iban": item.get("iban") or "",
                    "account_type": atype,
                    "is_depot": is_depot,
                    "balance": round(bal, 2),
                    "currency": str(item.get("currency") or "EUR"),
                }
            )

        positions: list[dict[str, Any]] = []
        if isinstance(inv_raw, dict):
            if inv_raw.get("totalMarketValue") is not None:
                depot_total = float(inv_raw.get("totalMarketValue") or 0.0)
            raw_pos = (
                inv_raw.get("breakdown")
                or inv_raw.get("positions")
                or inv_raw.get("assets")
                or []
            )
            for pos in raw_pos:
                if not isinstance(pos, dict):
                    continue
                val = float(
                    pos.get("amount")
                    or pos.get("marketValue")
                    or pos.get("value")
                    or 0.0
                )
                positions.append(
                    {
                        **pos,
                        "market_value": round(val, 2),
                        "ticker": pos.get("tickerSymbol") or pos.get("ticker") or "",
                    }
                )

        ex_list = (
            ex_raw.get("exemptionOrders", [])
            if isinstance(ex_raw, dict)
            else (ex_raw if isinstance(ex_raw, list) else [])
        )
        ex_total = 0.0
        ex_used = 0.0
        for x in ex_list:
            if not isinstance(x, dict):
                continue
            ta = (
                x.get("taxAllowance") if isinstance(x.get("taxAllowance"), dict) else {}
            )
            amt = float(x.get("amount") or ta.get("taxAllowanceTotal") or 0.0)
            used = float(
                x.get("used")
                if x.get("used") is not None
                else (x.get("usedAmount") or ta.get("taxAllowanceUsed") or 0.0)
            )
            ex_total += amt
            ex_used += used

        cf = cf_raw if isinstance(cf_raw, dict) else {}
        periods = cf.get("periods") if isinstance(cf.get("periods"), list) else []
        latest_cf = periods[-1] if periods and isinstance(periods[-1], dict) else cf
        monthly_income = float(latest_cf.get("income") or 0.0)
        monthly_expenses = abs(float(latest_cf.get("expenses") or 0.0))
        cashflow_periods = [
            {
                "month": str(p.get("date") or "")[:7],
                "income": round(float(p.get("income") or 0.0), 2),
                "expenses": round(abs(float(p.get("expenses") or 0.0)), 2),
                "savings": round(float(p.get("savings") or 0.0), 2),
            }
            for p in periods
            if isinstance(p, dict) and len(str(p.get("date") or "")) >= 7
        ]

        return {
            "net_worth": round(cash_total + depot_total, 2),
            "cash_total": round(cash_total, 2),
            "depot_total": round(depot_total, 2),
            "monthly_income": round(monthly_income, 2),
            "monthly_expenses": round(monthly_expenses, 2),
            "exemption_total": round(ex_total, 2),
            "exemption_used": round(ex_used, 2),
            "accounts": accounts,
            "positions": positions,
            "history_points": history_points,
            "cashflow_periods": cashflow_periods,
        }


class FinanzflussCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator for native Finanzfluss Copilot accounts."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.config_entry = entry
        self.connection_type = "native_finanzfluss"
        self.client = FinanzflussClient(async_get_clientsession(hass))
        from ..mariadb_kv import HubStore

        self._token_store = HubStore(hass, 1, f"{DOMAIN}_ff_tokens_{entry.entry_id}")
        self._data_store = HubStore(hass, 1, f"{DOMAIN}_ff_cache_{entry.entry_id}")
        interval = max(
            600,
            int(
                entry.options.get(
                    "scan_interval", entry.data.get("scan_interval", 86400)
                )
            ),
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"Finanzfluss ({entry.data.get('email', 'Account')})",
            update_interval=timedelta(seconds=interval),
        )

    async def async_load_cache(self) -> None:
        """Load cached Finanzfluss snapshot from HA storage."""
        cached = await self._data_store.async_load()
        if isinstance(cached, dict) and cached:
            self.data = cached

    def _stale_fallback(self) -> dict[str, Any] | None:
        if (
            self.config_entry.options.get("keep_cached_on_unavailable", True)
            and self.data
        ):
            cached = dict(self.data)
            cached["stale"] = True
            return cached
        return None

    async def _async_update_data(self) -> dict[str, Any]:
        saved = await self._token_store.async_load()
        ff_tok = str(
            (saved or {}).get("ff_access_token")
            or self.config_entry.data.get("ff_access_token")
            or ""
        )
        wapi_tok = str(
            (saved or {}).get("wapi_access_token")
            or self.config_entry.data.get("wapi_access_token")
            or ""
        )
        ref_tok = str(
            (saved or {}).get("refresh_token")
            or self.config_entry.data.get("refresh_token")
            or ""
        )
        try:
            data = await self.client.fetch_all(ff_tok, wapi_tok)
            data["stale"] = False
            await self._data_store.async_save(data)
            return data
        except FinanzflussAuthError as err:
            if ref_tok:
                try:
                    ref = await self.client.refresh_tokens(ref_tok)
                    new_ff = str(
                        ref.get("accessToken") or ref.get("ffAccessToken") or ff_tok
                    )
                    new_wapi = str(ref.get("wapiAccessToken") or wapi_tok)
                    new_ref = str(ref.get("refreshToken") or ref_tok)
                    await self._token_store.async_save(
                        {
                            "ff_access_token": new_ff,
                            "wapi_access_token": new_wapi,
                            "refresh_token": new_ref,
                        }
                    )
                    self.hass.data.setdefault(DOMAIN, {}).setdefault(
                        "_ignore_next_reload", set()
                    ).add(self.config_entry.entry_id)
                    self.hass.config_entries.async_update_entry(
                        self.config_entry,
                        data={
                            **self.config_entry.data,
                            "ff_access_token": new_ff,
                            "wapi_access_token": new_wapi,
                            "refresh_token": new_ref,
                        },
                    )
                    data = await self.client.fetch_all(new_ff, new_wapi)
                    data["stale"] = False
                    await self._data_store.async_save(data)
                    return data
                except (TimeoutError, aiohttp.ClientError) as net_err:
                    if (stale := self._stale_fallback()) is not None:
                        return stale
                    raise UpdateFailedUnreachable(
                        f"Finanzfluss unreachable during refresh: {type(net_err).__name__}: {net_err}"
                    ) from net_err
                except UpdateFailed:
                    if (stale := self._stale_fallback()) is not None:
                        return stale
                    raise
                except FinanzflussAuthError as _exc:
                    _LOGGER.debug("Finanzfluss token refresh rejected: %s", _exc)
            self.config_entry.async_start_reauth(self.hass)
            if (stale := self._stale_fallback()) is not None:
                return stale
            raise ConfigEntryAuthFailed(str(err)) from err
        except (TimeoutError, aiohttp.ClientError) as err:
            if (stale := self._stale_fallback()) is not None:
                return stale
            raise UpdateFailedUnreachable(
                f"Finanzfluss unreachable: {type(err).__name__}: {err}"
            ) from err
        except UpdateFailed:
            if (stale := self._stale_fallback()) is not None:
                return stale
            raise


FF_SENSOR_SPECS: tuple[
    tuple[str, str, str, str | None, SensorDeviceClass | None], ...
] = (
    (
        "net_worth",
        "Net Worth",
        "mdi:chart-areaspline",
        "EUR",
        SensorDeviceClass.MONETARY,
    ),
    ("cash_total", "Cash Balance", "mdi:cash", "EUR", SensorDeviceClass.MONETARY),
    ("depot_total", "Depot Value", "mdi:finance", "EUR", SensorDeviceClass.MONETARY),
    (
        "monthly_income",
        "Monthly Income",
        "mdi:arrow-down-circle",
        "EUR",
        SensorDeviceClass.MONETARY,
    ),
    (
        "monthly_expenses",
        "Monthly Expenses",
        "mdi:arrow-up-circle",
        "EUR",
        SensorDeviceClass.MONETARY,
    ),
    (
        "exemption_used",
        "Exemption Used",
        "mdi:shield-half-full",
        "EUR",
        SensorDeviceClass.MONETARY,
    ),
    (
        "exemption_total",
        "Exemption Limit",
        "mdi:shield-check",
        "EUR",
        SensorDeviceClass.MONETARY,
    ),
)


class FinanzflussSensor(CoordinatorEntity[FinanzflussCoordinator], SensorEntity):
    """Declarative sensor for Finanzfluss Copilot."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: FinanzflussCoordinator,
        entry: ConfigEntry,
        version: str,
        spec: tuple[str, str, str, str | None, SensorDeviceClass | None],
    ) -> None:
        super().__init__(coordinator)
        self._key, name, icon, unit, dev_cls = spec
        email = str(entry.data.get("email") or entry.entry_id[:8])
        self._attr_unique_id = f"{entry.entry_id}_ff_{self._key}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = dev_cls
        if dev_cls == SensorDeviceClass.MONETARY:
            self._attr_state_class = SensorStateClass.TOTAL
        self._attr_device_info = get_bank_device_info(
            entry=entry,
            bank_code=f"ff_{entry.entry_id[:8]}",
            bank_name=f"Finanzfluss ({email})",
            version=version,
        )

    @property
    def native_value(self) -> Any:
        return (self.coordinator.data or {}).get(self._key)
