"""Home Assistant DataUpdateCoordinator for MoneyManager PC Manager."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from ..const import CONF_MIGRATED_FROM
from .moneymanager_helpers import (
    CONNECTION_TYPE_MONEYMANAGER,
    DEFAULT_MM_HOST,
    DEFAULT_MM_PORT,
    MM_STORAGE_PREFIX,
    MoneyManagerAuthError,
    MoneyManagerConnectionError,
    MoneyManagerResponseError,
)

_LOGGER = logging.getLogger(__name__)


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
        from .moneymanager import MoneyManagerApiClient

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
            legacy_id = str(self.entry.data.get(CONF_MIGRATED_FROM) or "")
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
