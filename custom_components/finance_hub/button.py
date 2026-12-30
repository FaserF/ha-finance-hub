"""Button platform for the FinTS Banking integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_CONNECTION_TYPE,
    CONNECTION_TYPE_FINTS,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from .coordinator import FinTSDataUpdateCoordinator
from .helpers import get_bank_device_info, get_integration_version
from .providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)
from .providers.moneymanager_entities import MoneyManagerUpdateButton


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up FinTS button entities."""
    if entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_MONEYMANAGER:
        async_add_entities(
            [MoneyManagerUpdateButton(hass.data[DOMAIN][entry.entry_id], entry)]
        )
        return
    if entry.data.get(CONF_CONNECTION_TYPE) in (
        CONNECTION_TYPE_HUB,
        CONNECTION_TYPE_TR_NATIVE,
        CONNECTION_TYPE_TRADING212,
        CONNECTION_TYPE_ALPACA,
        CONNECTION_TYPE_FINANZFLUSS,
    ):
        return
    coordinator: FinTSDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    version = get_integration_version(hass)

    async_add_entities([FinTSSyncButton(coordinator, entry, version)])


class FinTSSyncButton(CoordinatorEntity[FinTSDataUpdateCoordinator], ButtonEntity):
    """Button to manually trigger FinTS bank synchronization."""

    _attr_device_class = ButtonDeviceClass.UPDATE
    _attr_icon = "mdi:sync"

    def __init__(
        self,
        coordinator: FinTSDataUpdateCoordinator,
        entry: ConfigEntry,
        version: str,
    ) -> None:
        """Initialize the sync button."""
        super().__init__(coordinator)
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_sync"
        self._attr_name = "Sync Bank Data"
        self._attr_device_info = get_bank_device_info(entry, version)

    @property
    def available(self) -> bool:
        """Return True if button is available."""
        return True

    async def async_press(self) -> None:
        """Handle button press to refresh data."""
        if self.coordinator.connection_type == CONNECTION_TYPE_FINTS:
            self.coordinator._force_full_sync = True
        await self.coordinator.async_request_refresh()
