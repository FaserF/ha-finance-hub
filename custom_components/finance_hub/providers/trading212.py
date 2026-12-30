"""Native Trading 212 provider client, coordinator, entities & order services."""

from __future__ import annotations

import asyncio
import base64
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
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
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

T212_URLS = {
    "live": "https://live.trading212.com",
    "demo": "https://demo.trading212.com",
}


class Trading212AuthError(Exception):
    """Invalid, revoked, expired, or IP-restricted Trading 212 API credentials (401)."""


class Trading212PermissionError(Exception):
    """Authenticated Trading 212 API key lacks required endpoint scope (403)."""


class Trading212Client:
    """Async Trading 212 REST v0 client."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        api_secret: str,
        env: str = "live",
    ) -> None:
        self._session = session
        self.env = env if env in T212_URLS else "live"
        self._base = T212_URLS[self.env]
        clean_key = (api_key or "").strip()
        clean_secret = (api_secret or "").strip()
        if clean_secret:
            token = base64.b64encode(f"{clean_key}:{clean_secret}".encode()).decode()
            auth_header = f"Basic {token}"
        else:
            auth_header = clean_key
        self._headers = {
            "Authorization": auth_header,
            "Accept": "application/json",
        }
        self._instruments_cache: dict[str, dict[str, Any]] = {}
        self._instruments_updated_at: float = 0.0
        self._account_currency: str = "EUR"
        self._account_info_updated_at: float = 0.0
        self._optional_cache: dict[str, tuple[float, Any]] = {}

    async def _request(
        self, method: str, path: str, *, json_body: dict[str, Any] | None = None
    ) -> Any:
        url = f"{self._base}{path}"
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                async with self._session.request(
                    method,
                    url,
                    headers=self._headers,
                    json=json_body,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status == 401:
                        raise Trading212AuthError(
                            "Trading 212 HTTP 401 Unauthorized "
                            "(invalid/revoked API key or IP allowlist restriction)"
                        )
                    if resp.status == 403:
                        raise Trading212PermissionError(
                            f"Trading 212 HTTP 403 Forbidden on {path} "
                            "(missing API key scope)"
                        )
                    if resp.status == 429:
                        reset_at = resp.headers.get("x-ratelimit-reset")
                        suffix = f" (reset={reset_at})" if reset_at else ""
                        raise UpdateFailed(
                            f"Trading 212 rate limit (429) on {path}{suffix}"
                        )
                    if resp.status >= 400:
                        raise UpdateFailed(f"Trading 212 HTTP {resp.status} on {path}")
                    if resp.content_length == 0:
                        return {}
                    return await resp.json()
            except TimeoutError as exc:
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(2)
        raise TimeoutError(f"Trading 212 request timed out on {path}") from last_exc

    async def verify(self) -> dict[str, Any]:
        """Verify credentials by fetching account summary/info."""
        data = await self._request("GET", "/api/v0/equity/account/info")
        return data if isinstance(data, dict) else {}

    async def _get_instruments_map(self) -> dict[str, dict[str, Any]]:
        import time

        now = time.monotonic()
        if self._instruments_cache and (now - self._instruments_updated_at) < 86400:
            return self._instruments_cache
        try:
            raw = await self._request("GET", "/api/v0/equity/metadata/instruments")
            if isinstance(raw, list):
                self._instruments_cache = {
                    str(item["ticker"]): item
                    for item in raw
                    if isinstance(item, dict) and item.get("ticker")
                }
                self._instruments_updated_at = now
        except (
            Trading212AuthError,
            Trading212PermissionError,
            UpdateFailed,
            TimeoutError,
            aiohttp.ClientError,
        ) as err:
            _LOGGER.debug("Trading 212 instrument metadata skipped: %s", err)
        return self._instruments_cache

    async def _fetch_optional(
        self, path: str, default: Any, *, ttl_seconds: float = 300.0
    ) -> Any:
        import time

        now = time.monotonic()
        cached = self._optional_cache.get(path)
        if cached and (now - cached[0]) < ttl_seconds:
            return cached[1]
        try:
            data = await self._request("GET", path)
            self._optional_cache[path] = (now, data)
            return data
        except (Trading212AuthError, Trading212PermissionError) as err:
            _LOGGER.debug("Trading 212 optional endpoint %s auth/scope skip: %s", path, err)
            return cached[1] if cached else default
        except (UpdateFailed, TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.debug("Trading 212 optional endpoint %s skipped: %s", path, err)
            return cached[1] if cached else default

    async def fetch_all(self) -> dict[str, Any]:
        """Fetch cash, summary, positions, pies & open orders."""
        import time

        cash_raw = await self._request("GET", "/api/v0/equity/account/cash")
        pos_raw = await self._request("GET", "/api/v0/equity/portfolio")
        orders_raw = await self._fetch_optional("/api/v0/equity/orders", [], ttl_seconds=300.0)
        pies_raw = await self._fetch_optional("/api/v0/equity/pies", [], ttl_seconds=300.0)
        now = time.monotonic()
        if not self._account_info_updated_at or (now - self._account_info_updated_at) >= 86400.0:
            try:
                info = await self.verify()
                if info.get("currencyCode"):
                    self._account_currency = str(info["currencyCode"]).upper()
                self._account_info_updated_at = now
            except (
                Trading212AuthError,
                Trading212PermissionError,
                UpdateFailed,
                TimeoutError,
                aiohttp.ClientError,
            ) as err:
                _LOGGER.debug("Trading 212 account info skipped: %s", err)

        cash = cash_raw if isinstance(cash_raw, dict) else {}
        raw_positions = pos_raw if isinstance(pos_raw, list) else []
        orders = orders_raw if isinstance(orders_raw, list) else []
        pies = pies_raw if isinstance(pies_raw, list) else []
        inst_map = await self._get_instruments_map() if raw_positions else {}
        positions: list[dict[str, Any]] = []
        for pos in raw_positions:
            if not isinstance(pos, dict):
                continue
            meta = inst_map.get(str(pos.get("ticker") or ""))
            if meta:
                pos = {
                    **pos,
                    "isin": pos.get("isin") or meta.get("isin") or "",
                    "name": pos.get("name") or meta.get("name") or meta.get("shortName") or pos.get("ticker") or "",
                    "currencyCode": pos.get("currencyCode") or meta.get("currencyCode") or "",
                    "type": pos.get("type") or meta.get("type") or "",
                }
            positions.append(pos)

        free_cash = float(cash.get("free") or 0.0)
        invested = float(cash.get("invested") or 0.0)
        ppl = float(cash.get("ppl") or 0.0)
        total = float(cash.get("total") or (free_cash + invested + ppl))
        return {
            "free_cash": round(free_cash, 2),
            "invested": round(invested, 2),
            "ppl": round(ppl, 2),
            "total_value": round(total, 2),
            "positions": positions,
            "positions_count": len(positions),
            "orders": orders,
            "orders_count": len(orders),
            "pies": pies,
            "pies_count": len(pies),
            "currency": self._account_currency,
        }

    def _guard_demo_or_confirmed(
        self, confirm_live: bool, action: str = "order action"
    ) -> None:
        if self.env == "live" and not confirm_live:
            raise HomeAssistantError(
                f"Trading 212 {action} on live accounts requires confirm_live=true."
            )

    async def get_orders(self) -> list[dict[str, Any]]:
        """List open equity orders on Trading 212."""
        data = await self._request("GET", "/api/v0/equity/orders")
        return data if isinstance(data, list) else []

    async def get_dividends(self, limit: int = 50) -> dict[str, Any]:
        """Fetch historical dividends paid into the Trading 212 account."""
        safe_limit = max(1, min(int(limit), 50))
        data = await self._request(
            "GET", f"/api/v0/history/dividends?limit={safe_limit}"
        )
        return (
            data
            if isinstance(data, dict)
            else {"items": data if isinstance(data, list) else []}
        )

    async def place_market_order(
        self,
        ticker: str,
        quantity: float,
        *,
        confirm_live: bool = False,
    ) -> dict[str, Any]:
        """Place a market buy (positive qty) or sell (negative qty) order."""
        self._guard_demo_or_confirmed(confirm_live, "market order placement")
        clean_ticker = str(ticker or "").strip()
        if not clean_ticker:
            raise HomeAssistantError("Trading 212 ticker is required.")
        if float(quantity) == 0.0:
            raise HomeAssistantError("Trading 212 order quantity must be non-zero.")
        res = await self._request(
            "POST",
            "/api/v0/equity/orders/market",
            json_body={"ticker": clean_ticker, "quantity": float(quantity)},
        )
        return res if isinstance(res, dict) else {"result": res}

    async def place_limit_order(
        self,
        ticker: str,
        quantity: float,
        limit_price: float,
        *,
        time_validity: str = "DAY",
        confirm_live: bool = False,
    ) -> dict[str, Any]:
        """Place a limit buy (positive qty) or sell (negative qty) order."""
        self._guard_demo_or_confirmed(confirm_live, "limit order placement")
        clean_ticker = str(ticker or "").strip()
        if not clean_ticker:
            raise HomeAssistantError("Trading 212 ticker is required.")
        if float(quantity) == 0.0 or float(limit_price) <= 0.0:
            raise HomeAssistantError(
                "Trading 212 quantity must be non-zero and limit_price > 0."
            )
        validity = (
            time_validity if time_validity in ("DAY", "GOOD_TILL_CANCEL") else "DAY"
        )
        res = await self._request(
            "POST",
            "/api/v0/equity/orders/limit",
            json_body={
                "ticker": clean_ticker,
                "quantity": float(quantity),
                "limitPrice": float(limit_price),
                "timeValidity": validity,
            },
        )
        return res if isinstance(res, dict) else {"result": res}

    async def cancel_order(self, order_id: str, *, confirm_live: bool = False) -> None:
        self._guard_demo_or_confirmed(confirm_live, "order cancellation")
        await self._request("DELETE", f"/api/v0/equity/orders/{order_id}")

    async def cancel_all_orders(self, *, confirm_live: bool = False) -> int:
        self._guard_demo_or_confirmed(confirm_live, "bulk order cancellation")
        orders = await self._request("GET", "/api/v0/equity/orders")
        if not isinstance(orders, list):
            return 0
        count = 0
        for o in orders:
            oid = o.get("id") if isinstance(o, dict) else None
            if oid is not None:
                await self.cancel_order(str(oid), confirm_live=confirm_live)
                count += 1
        return count


class Trading212Coordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator for native Trading 212 accounts."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.config_entry = entry
        self.connection_type = "native_trading212"
        env = str(entry.data.get("environment") or "live")
        interval = max(
            60,
            int(
                entry.options.get("poll_interval", entry.data.get("poll_interval", 300))
            ),
        )
        self._auth_failed_logged: bool = False
        self.client = Trading212Client(
            async_get_clientsession(hass),
            str(entry.data.get("api_key") or ""),
            str(entry.data.get("api_secret") or ""),
            env=env,
        )
        from ..mariadb_kv import HubStore

        self._store = HubStore(hass, 1, f"{DOMAIN}_t212_cache_{entry.entry_id}")
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"Trading 212 ({env})",
            update_interval=timedelta(seconds=interval),
        )

    async def async_load_cache(self) -> None:
        """Load cached Trading 212 portfolio from HA storage."""
        cached = await self._store.async_load()
        if isinstance(cached, dict) and cached:
            self.data = cached

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.fetch_all()
            data["stale"] = False
            self._auth_failed_logged = False
            if data != self.data:
                await self._store.async_save(data)
            return data
        except Trading212AuthError as err:
            if not getattr(self, "_auth_failed_logged", False):
                self._auth_failed_logged = True
                _LOGGER.warning(
                    "Trading 212 authentication failed (HTTP 401) for %s — check if the "
                    "API key was revoked/expired or restricted to an old IP address in "
                    "Trading 212 Settings -> API: %s",
                    self.config_entry.title,
                    err,
                )
                self.config_entry.async_start_reauth(self.hass)
            else:
                _LOGGER.debug(
                    "Trading 212 still returning HTTP 401 for %s (reauth already triggered)",
                    self.config_entry.title,
                )
            if (
                self.config_entry.options.get("keep_cached_on_unavailable", True)
                and self.data
            ):
                cached = dict(self.data)
                cached["stale"] = True
                return cached
            raise ConfigEntryAuthFailed(str(err)) from err
        except (TimeoutError, aiohttp.ClientError) as err:
            if (
                self.config_entry.options.get("keep_cached_on_unavailable", True)
                and self.data
            ):
                cached = dict(self.data)
                cached["stale"] = True
                return cached
            raise UpdateFailedUnreachable(
                f"Trading 212 unreachable: {type(err).__name__}: {err}"
            ) from err
        except UpdateFailed:
            if (
                self.config_entry.options.get("keep_cached_on_unavailable", True)
                and self.data
            ):
                cached = dict(self.data)
                cached["stale"] = True
                return cached
            raise


T212_SENSOR_SPECS: tuple[
    tuple[str, str, str, str | None, SensorDeviceClass | None], ...
] = (
    ("total_value", "Total Value", "mdi:chart-line", "EUR", SensorDeviceClass.MONETARY),
    ("free_cash", "Free Cash", "mdi:cash", "EUR", SensorDeviceClass.MONETARY),
    ("invested", "Invested", "mdi:piggy-bank", "EUR", SensorDeviceClass.MONETARY),
    ("ppl", "Unrealized PnL", "mdi:trending-up", "EUR", SensorDeviceClass.MONETARY),
    ("positions_count", "Open Positions", "mdi:briefcase", None, None),
    ("pies_count", "Active Pies", "mdi:chart-pie", None, None),
    ("orders_count", "Open Orders", "mdi:format-list-bulleted", None, None),
)


class Trading212Sensor(CoordinatorEntity[Trading212Coordinator], SensorEntity):
    """Declarative sensor for Trading 212."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: Trading212Coordinator,
        entry: ConfigEntry,
        version: str,
        spec: tuple[str, str, str, str | None, SensorDeviceClass | None],
    ) -> None:
        super().__init__(coordinator)
        self._key, name, icon, unit, dev_cls = spec
        env = str(entry.data.get("environment") or "live")
        self._attr_unique_id = f"{entry.entry_id}_t212_{self._key}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = dev_cls
        if dev_cls == SensorDeviceClass.MONETARY:
            self._attr_state_class = SensorStateClass.TOTAL
        elif unit is None:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = get_bank_device_info(
            entry=entry,
            bank_code=f"t212_{entry.entry_id[:8]}",
            bank_name=f"Trading 212 ({env.title()})",
            version=version,
        )

    @property
    def native_value(self) -> Any:
        return (self.coordinator.data or {}).get(self._key)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._key == "total_value" and self.coordinator.data:
            return {
                "positions": (self.coordinator.data.get("positions") or [])[:30],
                "pies_count": self.coordinator.data.get("pies_count", 0),
            }
        return None
