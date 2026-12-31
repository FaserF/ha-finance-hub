"""Sensor platform for the FinTS Banking integration."""

from __future__ import annotations

import logging
from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_APPLICANT_NAME,
    ATTR_DATE,
    ATTR_IBAN,
    ATTR_PURPOSE,
    CONF_BANK_CODE,
    CONF_BLZ,
    CONF_CUSTOMER_ID,
    CONF_LOGIN,
    CONF_PIN,
    CONF_PRODUCT_ID,
    CONF_SERVER,
    CONF_TR_PHONE_NUMBER,
    DEFAULT_PRODUCT_ID,
)
from .coordinator import FinTSDataUpdateCoordinator
from .helpers import (
    get_account_device_info,
    get_bank_device_id,
    get_bank_device_info,
    mask_iban,
)
from .traderepublic_coordinator import TradeRepublicNativeCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORM_SCHEMA = cv.PLATFORM_SCHEMA.extend(
    {
        vol.Required(
            vol.Any("bank_identification_number", CONF_BANK_CODE, CONF_BLZ)
        ): vol.Coerce(str),
        vol.Required(vol.Any("username", CONF_LOGIN)): cv.string,
        vol.Required(CONF_PIN): cv.string,
        vol.Required(vol.Any("url", CONF_SERVER)): cv.string,
        vol.Optional(CONF_CUSTOMER_ID, default=""): cv.string,
        vol.Optional(CONF_PRODUCT_ID, default=DEFAULT_PRODUCT_ID): cv.string,
        vol.Optional("accounts"): vol.All(cv.ensure_list, [dict]),
    },
    extra=vol.ALLOW_EXTRA,
)


class FinTSLastTransactionSensor(
    CoordinatorEntity[FinTSDataUpdateCoordinator], SensorEntity
):
    """Sensor tracking the last transaction of an account."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_icon = "mdi:swap-horizontal"
    _unrecorded_attributes = frozenset({ATTR_APPLICANT_NAME, ATTR_PURPOSE, ATTR_IBAN})

    def __init__(
        self,
        coordinator: FinTSDataUpdateCoordinator,
        entry: ConfigEntry,
        account_key: str,
        version: str,
    ) -> None:
        """Initialize the last transaction sensor."""
        super().__init__(coordinator)
        self.entry = entry
        self.account_key = account_key
        self._attr_unique_id = f"{entry.entry_id}_{account_key}_last_transaction"

        account = (
            coordinator.data.get("accounts", {}).get(account_key, {})
            if coordinator.data
            else {}
        )
        iban = account.get("iban", account_key)
        masked = mask_iban(iban)
        via_id = (
            get_bank_device_id(coordinator.hass, entry, version)
            if coordinator.hass is not None
            else None
        )
        custom_name = entry.data.get("account_names", {}).get(
            account_key
        ) or entry.options.get("account_names", {}).get(account_key)
        if custom_name:
            self._attr_name = f"Last Transaction {custom_name}"
        else:
            self._attr_name = (
                "Last Transaction"
                if via_id is not None
                else f"Last Transaction {masked}"
            )

        self._attr_device_info = get_account_device_info(
            entry,
            iban=iban or account_key,
            bic=account.get("bic"),
            bank_code=account.get("blz"),
            version=version,
            via_device_id=via_id,
        )

    @property
    def available(self) -> bool:
        """Return True if account exists in coordinator data."""
        return (
            self.coordinator.data is not None
            and self.account_key in self.coordinator.data.get("accounts", {})
        )

    @property
    def _account_data(self) -> dict[str, Any]:
        """Get account dictionary from coordinator data."""
        if not self.coordinator.data:
            return {}
        return self.coordinator.data.get("accounts", {}).get(self.account_key, {})

    @property
    def _last_tx(self) -> dict[str, Any] | None:
        """Get last transaction dictionary."""
        return self._account_data.get("last_transaction")

    @property
    def native_value(self) -> float:
        """Return the transaction amount (0.0 if none recorded)."""
        tx = self._last_tx
        if not tx:
            return 0.0
        return float(tx.get("amount", 0.0))

    @property
    def native_unit_of_measurement(self) -> str:
        """Return the transaction currency."""
        tx = self._last_tx
        if not tx:
            return str(self._account_data.get("currency", "EUR"))
        return str(tx.get("currency", "EUR"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return transaction details."""
        tx = self._last_tx or {}
        return {
            ATTR_IBAN: mask_iban(self._account_data.get("iban", self.account_key)),
            ATTR_DATE: tx.get("date") or "None",
            ATTR_PURPOSE: tx.get("purpose") or "None",
            "amount": float(tx.get("amount", 0.0)) if tx else 0.0,
            "currency": str(tx.get("currency") or self._account_data.get("currency") or "EUR"),
        }


TR_SENSOR_SPECS: tuple[
    tuple[str, str, str, str | None, SensorDeviceClass | None], ...
] = (
    (
        "net_value",
        "Total Account Value",
        "mdi:chart-line",
        "EUR",
        SensorDeviceClass.MONETARY,
    ),
    ("available_cash", "Cash Balance", "mdi:cash", "EUR", SensorDeviceClass.MONETARY),
    (
        "invested_capital",
        "Invested Capital",
        "mdi:piggy-bank",
        "EUR",
        SensorDeviceClass.MONETARY,
    ),
    (
        "total_profit",
        "Total Return",
        "mdi:trending-up",
        "EUR",
        SensorDeviceClass.MONETARY,
    ),
    ("total_profit_percent", "Total Return %", "mdi:percent", "%", None),
    (
        "exemption_total",
        "Exemption Limit",
        "mdi:shield-check",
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
    ("savings_plans_count", "Active Savings Plans", "mdi:calendar-sync", None, None),
)


class TradeRepublicNativeSensor(
    CoordinatorEntity[TradeRepublicNativeCoordinator], SensorEntity
):
    """Unified sensor for native Trade Republic accounts inside ha-fints."""

    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"positions"})

    def __init__(
        self,
        coordinator: TradeRepublicNativeCoordinator,
        entry: ConfigEntry,
        version: str,
        spec: tuple[str, str, str, str | None, SensorDeviceClass | None],
    ) -> None:
        super().__init__(coordinator)
        self._key, name, icon, unit, dev_cls = spec
        phone = str(entry.data.get(CONF_TR_PHONE_NUMBER, entry.entry_id))
        digits = "".join(ch for ch in phone if ch.isdigit())
        display_name = (
            f"Trade Republic (•••{digits[-4:]})" if len(digits) >= 4 else "Trade Republic"
        )
        self._attr_unique_id = f"{entry.entry_id}_tr_{self._key}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = dev_cls
        if dev_cls == SensorDeviceClass.MONETARY:
            self._attr_state_class = SensorStateClass.TOTAL
        elif unit == "%" or unit is None:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = get_bank_device_info(
            bank_code=f"tr_{phone.replace('+', '')}",
            bank_name=display_name,
            version=version,
        )

    @property
    def available(self) -> bool:
        """Return True whenever coordinator has live or cached data."""
        return self.coordinator.data is not None

    @property
    def native_value(self) -> Any:
        if not self.coordinator.data:
            return None
        val = self.coordinator.data.get(self._key)
        if val is None:
            return 0 if self._key == "savings_plans_count" else 0.0
        return val

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._key == "net_value" and self.coordinator.data:
            return {
                "positions": list(self.coordinator.data.get("positions") or [])[:30],
                "last_success": self.coordinator.data.get("last_success") or "Never",
            }
        return None
