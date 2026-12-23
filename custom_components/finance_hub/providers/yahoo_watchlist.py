"""Native Yahoo Finance watchlist coordinator and sensor entities (replaces yahoofinance)."""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)

from ..const import CONF_YAHOO_WATCHLIST_SYMBOLS, DOMAIN
from .yahoo import async_fetch_yahoo_market_overview

_LOGGER = logging.getLogger(__name__)
YAHOO_WATCHLIST_KEY = "yahoo_watchlist_coordinator"


def parse_watchlist_symbols(raw: Any) -> list[str]:
    """Parse comma/newline/list ticker definitions into normalized unique Yahoo symbols."""
    if isinstance(raw, list):
        items = [str(x).strip().upper() for x in raw]
    else:
        items = [p.strip().upper() for p in re.split(r"[\s,;]+", str(raw or ""))]
    seen: set[str] = set()
    out: list[str] = []
    for sym in items:
        if sym and sym not in seen:
            seen.add(sym)
            out.append(sym)
    return out


class YahooWatchlistCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Polls configured Yahoo Finance watchlist symbols every 15 minutes."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.config_entry = entry
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Finance Hub Yahoo Watchlist",
            update_interval=timedelta(minutes=15),
        )

    def symbols(self) -> list[str]:
        merged = {**self.config_entry.data, **self.config_entry.options}
        return parse_watchlist_symbols(merged.get(CONF_YAHOO_WATCHLIST_SYMBOLS, ""))

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        syms = self.symbols()
        if not syms:
            return {}
        session = async_get_clientsession(self.hass)
        return await async_fetch_yahoo_market_overview(session, syms)


class YahooTickerSensor(CoordinatorEntity[YahooWatchlistCoordinator], SensorEntity):
    """Sensor exposing a single Yahoo Finance quote (drop-in replacement for yahoofinance)."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:finance"

    def __init__(
        self,
        coordinator: YahooWatchlistCoordinator,
        entry: ConfigEntry,
        symbol: str,
        version: str,
    ) -> None:
        super().__init__(coordinator)
        self._symbol = symbol.upper()
        slug = re.sub(r"[^a-z0-9]+", "_", self._symbol.lower()).strip("_")
        self._attr_unique_id = f"{entry.entry_id}_yahoo_{slug}"
        self._attr_name = f"Yahoo {self._symbol}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_yahoo_watchlist")},
            name="Finance Hub Market Data (Yahoo)",
            manufacturer="FaserF / Yahoo Finance",
            model="Native Market Watchlist",
            sw_version=version,
        )

    @property
    def native_value(self) -> float | None:
        quote_data = (self.coordinator.data or {}).get(self._symbol)
        if not isinstance(quote_data, dict):
            return None
        val = quote_data.get("price")
        try:
            return float(val) if val is not None else None
        except (TypeError, ValueError):
            return None

    @property
    def native_unit_of_measurement(self) -> str | None:
        quote_data = (self.coordinator.data or {}).get(self._symbol)
        if isinstance(quote_data, dict) and quote_data.get("currency"):
            return str(quote_data["currency"])
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        quote_data = (self.coordinator.data or {}).get(self._symbol) or {}
        return {
            "symbol": self._symbol,
            "exchange": quote_data.get("exchange"),
            "change_pct": quote_data.get("change_pct"),
            "high_52w": quote_data.get("high_52w"),
            "low_52w": quote_data.get("low_52w"),
            "yahoo_url": quote_data.get("yahoo_url"),
        }
