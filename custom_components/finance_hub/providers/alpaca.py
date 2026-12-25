"""Native Alpaca Markets provider (Paper Trading write services + live read)."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.components.binary_sensor import BinarySensorEntity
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
    from homeassistant.helpers.update_coordinator import (  # type: ignore[attr-defined]
        UpdateFailedUnreachable,
    )
except ImportError:
    UpdateFailedUnreachable = UpdateFailed

from ..const import DOMAIN
from ..helpers import get_bank_device_info

_LOGGER = logging.getLogger(__name__)

ALPACA_URLS = {
    "paper": "https://paper-api.alpaca.markets/v2",
    "live": "https://api.alpaca.markets/v2",
}


class AlpacaAuthError(Exception):
    """Invalid Alpaca API keys."""


class AlpacaClient:
    """Async Alpaca Markets REST v2 client."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        key_id: str,
        secret_key: str,
        mode: str = "paper",
    ) -> None:
        self._session = session
        self.mode = mode if mode in ALPACA_URLS else "paper"
        self._base = ALPACA_URLS[self.mode]
        self._headers = {
            "APCA-API-KEY-ID": key_id,
            "APCA-API-SECRET-KEY": secret_key,
            "Accept": "application/json",
        }

    async def _request(
        self, method: str, path: str, json_body: dict[str, Any] | None = None
    ) -> Any:
        url = f"{self._base}{path}"
        async with self._session.request(
            method,
            url,
            headers=self._headers,
            json=json_body,
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            if resp.status in (401, 403):
                raise AlpacaAuthError(f"Alpaca auth failed ({resp.status})")
            if resp.status >= 400:
                txt = await resp.text()
                raise UpdateFailed(f"Alpaca HTTP {resp.status}: {txt[:160]}")
            if resp.content_length == 0:
                return {}
            return await resp.json()

    async def verify(self) -> dict[str, Any]:
        data = await self._request("GET", "/account")
        return data if isinstance(data, dict) else {}

    async def fetch_all(self) -> dict[str, Any]:
        account, positions, orders, clock = await asyncio.gather(
            self._request("GET", "/account"),
            self._request("GET", "/positions"),
            self._request("GET", "/orders?status=open"),
            self._request("GET", "/clock"),
        )

        acc = account if isinstance(account, dict) else {}
        pos = positions if isinstance(positions, list) else []
        ords = orders if isinstance(orders, list) else []
        clk = clock if isinstance(clock, dict) else {}

        equity = float(acc.get("equity") or 0.0)
        last_eq = float(acc.get("last_equity") or equity)
        return {
            "equity": round(equity, 2),
            "cash": round(float(acc.get("cash") or 0.0), 2),
            "buying_power": round(float(acc.get("buying_power") or 0.0), 2),
            "portfolio_value": round(float(acc.get("portfolio_value") or equity), 2),
            "day_pnl": round(equity - last_eq, 2),
            "positions": pos,
            "positions_count": len(pos),
            "orders_count": len(ords),
            "market_open": bool(clk.get("is_open", False)),
            "currency": str(acc.get("currency") or "USD"),
        }

    def _guard_paper_or_confirmed(self, confirm_live: bool) -> None:
        if self.mode == "live" and not confirm_live:
            raise HomeAssistantError(
                "Alpaca write services target Paper Trading by default; pass confirm_live=true for live accounts."
            )

    async def place_order(
        self, payload: dict[str, Any], *, confirm_live: bool = False
    ) -> dict[str, Any]:
        self._guard_paper_or_confirmed(confirm_live)
        res = await self._request("POST", "/orders", json_body=payload)
        return res if isinstance(res, dict) else {}

    async def cancel_order(self, order_id: str, *, confirm_live: bool = False) -> None:
        self._guard_paper_or_confirmed(confirm_live)
        await self._request("DELETE", f"/orders/{order_id}")

    async def close_position(
        self,
        symbol: str,
        qty: float | None = None,
        percentage: float | None = None,
        *,
        confirm_live: bool = False,
    ) -> None:
        self._guard_paper_or_confirmed(confirm_live)
        q = []
        if qty is not None:
            q.append(f"qty={qty}")
        if percentage is not None:
            q.append(f"percentage={percentage}")
        suffix = f"?{'&'.join(q)}" if q else ""
        await self._request("DELETE", f"/positions/{symbol}{suffix}")


class AlpacaCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator for native Alpaca Markets accounts."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.config_entry = entry
        self.connection_type = "native_alpaca"
        mode = str(entry.data.get("trading_mode") or "paper")
        interval = max(
            30,
            int(
                entry.options.get(
                    "update_interval", entry.data.get("update_interval", 60)
                )
            ),
        )
        self.client = AlpacaClient(
            async_get_clientsession(hass),
            str(entry.data.get("api_key_id") or ""),
            str(entry.data.get("api_secret_key") or ""),
            mode=mode,
        )
        from ..mariadb_kv import HubStore

        self._store = HubStore(hass, 1, f"{DOMAIN}_alpaca_cache_{entry.entry_id}")
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"Alpaca Markets ({mode.title()})",
            update_interval=timedelta(seconds=interval),
        )

    async def async_load_cache(self) -> None:
        """Load cached Alpaca portfolio from HA storage."""
        cached = await self._store.async_load()
        if isinstance(cached, dict) and cached:
            self.data = cached

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.fetch_all()
            data["stale"] = False
            if data != self.data:
                await self._store.async_save(data)
            return data
        except AlpacaAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            if (
                self.config_entry.options.get("keep_cached_on_unavailable", True)
                and self.data
            ):
                cached = dict(self.data)
                cached["stale"] = True
                return cached
            raise ConfigEntryAuthFailed(str(err)) from err
        except (UpdateFailed, TimeoutError, aiohttp.ClientError) as err:
            if (
                self.config_entry.options.get("keep_cached_on_unavailable", True)
                and self.data
            ):
                _LOGGER.debug("Alpaca update failed (%s); returning cached data", err)
                cached = dict(self.data)
                cached["stale"] = True
                return cached
            if isinstance(err, UpdateFailed):
                raise
            raise UpdateFailedUnreachable(f"Error communicating with Alpaca: {err}") from err


ALPACA_SENSOR_SPECS: tuple[
    tuple[str, str, str, str | None, SensorDeviceClass | None], ...
] = (
    (
        "portfolio_value",
        "Portfolio Value",
        "mdi:chart-line",
        "USD",
        SensorDeviceClass.MONETARY,
    ),
    ("equity", "Equity", "mdi:scale-balance", "USD", SensorDeviceClass.MONETARY),
    ("cash", "Cash", "mdi:cash", "USD", SensorDeviceClass.MONETARY),
    ("buying_power", "Buying Power", "mdi:flash", "USD", SensorDeviceClass.MONETARY),
    ("day_pnl", "Day PnL", "mdi:trending-up", "USD", SensorDeviceClass.MONETARY),
    ("positions_count", "Open Positions", "mdi:briefcase", None, None),
    ("orders_count", "Open Orders", "mdi:format-list-bulleted", None, None),
)


class AlpacaSensor(CoordinatorEntity[AlpacaCoordinator], SensorEntity):
    """Declarative sensor for Alpaca Markets."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: AlpacaCoordinator,
        entry: ConfigEntry,
        version: str,
        spec: tuple[str, str, str, str | None, SensorDeviceClass | None],
    ) -> None:
        super().__init__(coordinator)
        self._key, name, icon, unit, dev_cls = spec
        mode = str(entry.data.get("trading_mode") or "paper")
        self._attr_unique_id = f"{entry.entry_id}_alpaca_{self._key}"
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
            bank_code=f"alpaca_{entry.entry_id[:8]}",
            bank_name=f"Alpaca Markets ({mode.title()})",
            version=version,
        )

    @property
    def native_value(self) -> Any:
        return (self.coordinator.data or {}).get(self._key)


class AlpacaMarketOpenBinarySensor(
    CoordinatorEntity[AlpacaCoordinator], BinarySensorEntity
):
    """Binary sensor indicating whether the US stock market is open."""

    _attr_has_entity_name = True
    _attr_name = "Market Open"
    _attr_icon = "mdi:clock-outline"

    def __init__(
        self, coordinator: AlpacaCoordinator, entry: ConfigEntry, version: str
    ) -> None:
        super().__init__(coordinator)
        mode = str(entry.data.get("trading_mode") or "paper")
        self._attr_unique_id = f"{entry.entry_id}_alpaca_market_open"
        self._attr_device_info = get_bank_device_info(
            entry=entry,
            bank_code=f"alpaca_{entry.entry_id[:8]}",
            bank_name=f"Alpaca Markets ({mode.title()})",
            version=version,
        )

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("market_open", False))
