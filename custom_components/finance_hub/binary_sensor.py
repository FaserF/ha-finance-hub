"""Binary sensor platform for the FinTS Banking integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .analytics_sensor import get_portfolio_hub_device_info
from .const import (
    ATTR_BANK_CODE,
    ATTR_BANK_NAME,
    ATTR_LAST_UPDATE,
    CONF_CONNECTION_TYPE,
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
from .providers.alpaca import AlpacaCoordinator, AlpacaMarketOpenBinarySensor
from .providers.moneymanager_entities import MoneyManagerServerBinarySensor


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up FinTS binary sensor entities."""
    ctype = entry.data.get(CONF_CONNECTION_TYPE)
    if ctype == CONNECTION_TYPE_ALPACA:
        alp_coord: AlpacaCoordinator = hass.data[DOMAIN][entry.entry_id]
        async_add_entities(
            [
                AlpacaMarketOpenBinarySensor(
                    alp_coord, entry, get_integration_version(hass)
                )
            ]
        )
        return
    if ctype == CONNECTION_TYPE_MONEYMANAGER:
        async_add_entities(
            [MoneyManagerServerBinarySensor(hass.data[DOMAIN][entry.entry_id], entry)]
        )
        return
    if ctype == CONNECTION_TYPE_HUB:
        from .hub_coordinator import HUB_COORDINATOR_KEY

        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is not None:
            async_add_entities(
                [FinanceHubCancellationDueBinarySensor(hub, entry, get_integration_version(hass))]
            )
        return
    if ctype in (
        CONNECTION_TYPE_TR_NATIVE,
        CONNECTION_TYPE_TRADING212,
        CONNECTION_TYPE_FINANZFLUSS,
    ):
        return
    coordinator: FinTSDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    version = get_integration_version(hass)

    async_add_entities([FinTSConnectionBinarySensor(coordinator, entry, version)])


class FinTSConnectionBinarySensor(
    CoordinatorEntity[FinTSDataUpdateCoordinator], BinarySensorEntity
):
    """Binary sensor representing overall bank connectivity and status."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_icon = "mdi:bank-check"

    def __init__(
        self,
        coordinator: FinTSDataUpdateCoordinator,
        entry: ConfigEntry,
        version: str,
    ) -> None:
        """Initialize the connection status sensor."""
        super().__init__(coordinator)
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_connection"
        self._attr_name = "Bank Connection"
        self._attr_device_info = get_bank_device_info(entry, version)

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return self.coordinator.data is not None

    @property
    def is_on(self) -> bool:
        """Return True if connection is healthy and last update succeeded."""
        if not self.coordinator.last_update_success:
            return False
        if not self.coordinator.data:
            return False
        return not bool(self.coordinator.data.get("tan_required", False))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return consolidated bank connection, bank name, and TAN attributes."""
        if not self.coordinator.data:
            return {}
        data = self.coordinator.data
        tan_required = bool(data.get("tan_required", False))
        auth = data.get("auth", {})
        raw = {
            "connection_type": data.get("connection_type", "fints"),
            ATTR_BANK_NAME: data.get("bank_name"),
            ATTR_BANK_CODE: data.get("bank_code"),
            "active_tan_method": auth.get("current_tan_mechanism"),
            "available_tan_mechanisms": auth.get("tan_mechanisms", []),
            "tan_challenge_required": tan_required,
            "tan_action_required": (
                "Authenticate via your bank's push app or generate TAN to resume automatic updates"
                if tan_required
                else None
            ),
            "bank_info": data.get("bank_info"),
            "communication_endpoints": data.get("communication_endpoints"),
            "statements_count": data.get("statements_count", 0),
            "latest_statement_date": data.get("latest_statement_date"),
            "status_protocol": data.get("status_protocol", []),
            "psd2_consent_valid_until": data.get("psd2_consent_valid_until"),
            "psd2_days_remaining": data.get("psd2_days_remaining"),
            ATTR_LAST_UPDATE: (
                self.coordinator.last_update.isoformat()
                if self.coordinator.last_update
                else "Never"
            ),
        }
        if self.entry.options.get("keep_empty_attributes", False):
            return raw
        return {
            k: v
            for k, v in raw.items()
            if v is not None
            and not (
                isinstance(v, str)
                and v.strip().lower()
                in ("unknown", "unavailable", "none", "null", "n/a")
            )
        }


class FinanceHubCancellationDueBinarySensor(CoordinatorEntity[Any], BinarySensorEntity):
    """Binary sensor ON when any confirmed contract approaches its cancellation deadline."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:calendar-alert"

    def __init__(self, coordinator: Any, entry: ConfigEntry, version: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_contract_cancellation_due"
        self._attr_name = "Contract Cancellation Due"
        self._attr_device_info = get_portfolio_hub_device_info(version)

    def _due_contracts(self) -> list[dict[str, Any]]:
        data = self.coordinator.data or {}
        return [
            c
            for c in (data.get("contracts_lifecycle") or [])
            if c.get("cancellation_reminder_level") in ("30d", "7d", "1d", "overdue")
        ]

    @property
    def is_on(self) -> bool:
        return bool(self._due_contracts())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        due = self._due_contracts()
        deadlines = sorted(
            str(c.get("last_cancellation_date"))
            for c in due
            if c.get("last_cancellation_date")
        )
        days = sorted(
            int(c["days_until_cancellation"]) for c in due if c.get("days_until_cancellation") is not None
        )
        return {
            "due_contracts": [
                {
                    "name": c.get("name"),
                    "deadline": c.get("last_cancellation_date"),
                    "days_left": c.get("days_until_cancellation"),
                    "level": c.get("cancellation_reminder_level"),
                }
                for c in due
            ],
            "next_deadline_date": deadlines[0] if deadlines else None,
            "days_until_deadline": days[0] if days else None,
        }
