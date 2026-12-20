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
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .analytics_sensor import build_analytics_sensors
from .const import (
    ATTR_ACCOUNT,
    ATTR_ACCOUNT_NUMBER,
    ATTR_ACCOUNT_TYPE,
    ATTR_BALANCE_DATE,
    ATTR_BANK,
    ATTR_BANK_CODE,
    ATTR_BANK_NAME,
    ATTR_BIC,
    ATTR_CURRENCY,
    ATTR_HOLDINGS,
    ATTR_HOLDINGS_COUNT,
    ATTR_IBAN,
    ATTR_LAST_UPDATE,
    ATTR_OWNER_NAME,
    ATTR_PRODUCT_NAME,
    ATTR_SCHEDULED_DEBITS_COUNT,
    ATTR_STATUS,
    ATTR_SUBACCOUNT,
    ATTR_TOTAL_BALANCE,
    ATTR_TOTAL_HOLDINGS,
    ATTR_TRANSACTION_COUNT,
    CONF_BANK_CODE,
    CONF_BLZ,
    CONF_CONNECTION_TYPE,
    CONF_CUSTOMER_ID,
    CONF_LOGIN,
    CONF_PIN,
    CONF_PRODUCT_ID,
    CONF_SERVER,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_PRODUCT_ID,
    DOMAIN,
)
from .coordinator import FinTSDataUpdateCoordinator
from .enable_banking import normalize_psd2_product_name
from .helpers import (
    get_account_device_info,
    get_bank_device_id,
    get_bank_device_info,
    get_integration_version,
    mask_iban,
)
from .providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)
from .providers.alpaca import ALPACA_SENSOR_SPECS, AlpacaCoordinator, AlpacaSensor
from .providers.finanzfluss import (
    FF_SENSOR_SPECS,
    FinanzflussCoordinator,
    FinanzflussSensor,
)
from .providers.moneymanager import MoneyManagerCoordinator
from .providers.moneymanager_entities import build_moneymanager_sensors
from .providers.trading212 import (
    T212_SENSOR_SPECS,
    Trading212Coordinator,
    Trading212Sensor,
)
from .sensor_extra import (
    TR_SENSOR_SPECS,
    FinTSLastTransactionSensor,  # noqa: F401
    TradeRepublicNativeSensor,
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


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Import legacy YAML platform configuration into a config entry."""
    _LOGGER.warning(
        "Loading FinTS via YAML sensor configuration is deprecated. "
        "Migrating your configuration into an integration config entry automatically."
    )
    hass.async_create_task(
        hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_IMPORT},
            data=dict(config),
        )
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up FinTS / PSD2 banking sensors or standalone Wealth & Portfolio Hub."""
    version = get_integration_version(hass)
    conn_type = entry.data.get(CONF_CONNECTION_TYPE)
    if conn_type == CONNECTION_TYPE_HUB:
        from .ai_insights_sensor import build_ai_insight_sensors
        from .hub_coordinator import HUB_COORDINATOR_KEY

        async_add_entities(build_analytics_sensors(None, entry, version, hass=hass))
        hub_coord = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub_coord is not None:
            async_add_entities(build_ai_insight_sensors(hub_coord))
        return
    if conn_type == CONNECTION_TYPE_TRADING212:
        t212_coord: Trading212Coordinator = hass.data[DOMAIN][entry.entry_id]
        async_add_entities(
            [
                Trading212Sensor(t212_coord, entry, version, spec)
                for spec in T212_SENSOR_SPECS
            ]
        )
        return
    if conn_type == CONNECTION_TYPE_ALPACA:
        alp_coord: AlpacaCoordinator = hass.data[DOMAIN][entry.entry_id]
        async_add_entities(
            [
                AlpacaSensor(alp_coord, entry, version, spec)
                for spec in ALPACA_SENSOR_SPECS
            ]
        )
        return
    if conn_type == CONNECTION_TYPE_FINANZFLUSS:
        ff_coord: FinanzflussCoordinator = hass.data[DOMAIN][entry.entry_id]
        async_add_entities(
            [
                FinanzflussSensor(ff_coord, entry, version, spec)
                for spec in FF_SENSOR_SPECS
            ]
        )
        return
    if conn_type == CONNECTION_TYPE_MONEYMANAGER:
        mm_coord: MoneyManagerCoordinator = hass.data[DOMAIN][entry.entry_id]
        async_add_entities(build_moneymanager_sensors(mm_coord, entry))
        return
    if conn_type == CONNECTION_TYPE_TR_NATIVE:
        tr_coord: TradeRepublicNativeCoordinator = hass.data[DOMAIN][entry.entry_id]
        async_add_entities(
            [
                TradeRepublicNativeSensor(tr_coord, entry, version, spec)
                for spec in TR_SENSOR_SPECS
            ]
        )
        return

    coordinator: FinTSDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    is_psd2 = conn_type == CONNECTION_TYPE_ENABLE_BANKING

    entities: list[SensorEntity] = [
        FinTSTotalBalanceSensor(coordinator, entry, version),
    ]
    if not is_psd2:
        entities.append(FinTSTotalHoldingsSensor(coordinator, entry, version))
        entities.append(FinTSNetWorthSensor(coordinator, entry, version))

    # Add balance account sensors
    accounts = coordinator.data.get("accounts", {}) if coordinator.data else {}
    for key in accounts:
        entities.append(FinTSAccountBalanceSensor(coordinator, entry, key, version))
        entities.append(FinTSLastTransactionSensor(coordinator, entry, key, version))

    # Add holdings / depot account sensors (FinTS only — PSD2 does not support depots)
    if not is_psd2:
        holdings_accounts = (
            coordinator.data.get("holdings_accounts", {}) if coordinator.data else {}
        )
        for key in holdings_accounts:
            entities.append(
                FinTSHoldingsAccountSensor(coordinator, entry, key, version)
            )

    async_add_entities(entities)


class FinTSTotalBalanceSensor(
    CoordinatorEntity[FinTSDataUpdateCoordinator], SensorEntity
):
    """Sensor tracking total liquid balance across checking and savings accounts."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_icon = "mdi:bank"

    def __init__(
        self,
        coordinator: FinTSDataUpdateCoordinator,
        entry: ConfigEntry,
        version: str,
    ) -> None:
        """Initialize the total balance sensor."""
        super().__init__(coordinator)
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_total_balance"
        self._attr_name = "Total Bank Balance"
        self._attr_device_info = get_bank_device_info(entry, version)

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return self.coordinator.data is not None

    @property
    def native_value(self) -> float:
        """Return the total balance."""
        if not self.coordinator.data:
            return 0.0
        return float(self.coordinator.data.get("total_balance", 0.0))

    @property
    def native_unit_of_measurement(self) -> str:
        """Return the primary currency."""
        if not self.coordinator.data:
            return "EUR"
        return str(self.coordinator.data.get("currency", "EUR"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        if not self.coordinator.data:
            return {}
        accounts = self.coordinator.data.get("accounts", {})
        raw = {
            ATTR_BANK_CODE: self.coordinator.data.get("bank_code"),
            ATTR_BANK_NAME: self.coordinator.data.get("bank_name"),
            "account_count": len(accounts),
            ATTR_LAST_UPDATE: (
                self.coordinator.last_update.isoformat()
                if self.coordinator.last_update
                else "Never"
            ),
        }
        return {k: v for k, v in raw.items() if v is not None}


class FinTSTotalHoldingsSensor(
    CoordinatorEntity[FinTSDataUpdateCoordinator], SensorEntity
):
    """Sensor tracking cumulative investment portfolio / depot value."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_icon = "mdi:chart-line"

    def __init__(
        self,
        coordinator: FinTSDataUpdateCoordinator,
        entry: ConfigEntry,
        version: str,
    ) -> None:
        """Initialize the total holdings sensor."""
        super().__init__(coordinator)
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_total_holdings"
        self._attr_name = "Total Depot Value"
        self._attr_device_info = get_bank_device_info(entry, version)

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return self.coordinator.data is not None

    @property
    def native_value(self) -> float:
        """Return cumulative depot valuation."""
        if not self.coordinator.data:
            return 0.0
        return float(self.coordinator.data.get("total_holdings", 0.0))

    @property
    def native_unit_of_measurement(self) -> str:
        """Return currency."""
        return "EUR"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        if not self.coordinator.data:
            return {}
        holdings_accs = self.coordinator.data.get("holdings_accounts", {})
        raw = {
            ATTR_BANK_NAME: self.coordinator.data.get("bank_name"),
            "depot_count": len(holdings_accs),
            ATTR_LAST_UPDATE: (
                self.coordinator.last_update.isoformat()
                if self.coordinator.last_update
                else "Never"
            ),
        }
        return {k: v for k, v in raw.items() if v is not None}


class FinTSNetWorthSensor(CoordinatorEntity[FinTSDataUpdateCoordinator], SensorEntity):
    """Sensor tracking total net worth (cash balances + investment holdings)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_icon = "mdi:scale-balance"

    def __init__(
        self,
        coordinator: FinTSDataUpdateCoordinator,
        entry: ConfigEntry,
        version: str,
    ) -> None:
        """Initialize net worth sensor."""
        super().__init__(coordinator)
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_net_worth"
        self._attr_name = "Bank Net Worth"
        self._attr_device_info = get_bank_device_info(entry, version)

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return self.coordinator.data is not None

    @property
    def native_value(self) -> float:
        """Return combined net worth."""
        if not self.coordinator.data:
            return 0.0
        return float(self.coordinator.data.get("net_worth", 0.0))

    @property
    def native_unit_of_measurement(self) -> str:
        """Return currency."""
        return "EUR"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return breakdown attributes."""
        if not self.coordinator.data:
            return {}
        return {
            ATTR_TOTAL_BALANCE: self.coordinator.data.get("total_balance", 0.0),
            ATTR_TOTAL_HOLDINGS: self.coordinator.data.get("total_holdings", 0.0),
            ATTR_BANK_NAME: self.coordinator.data.get("bank_name"),
        }


class FinTSAccountBalanceSensor(
    CoordinatorEntity[FinTSDataUpdateCoordinator], SensorEntity
):
    """Sensor tracking balance of an individual bank account."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_icon = "mdi:cash-multiple"

    def __init__(
        self,
        coordinator: FinTSDataUpdateCoordinator,
        entry: ConfigEntry,
        account_key: str,
        version: str,
    ) -> None:
        """Initialize the account balance sensor."""
        super().__init__(coordinator)
        self.entry = entry
        self.account_key = account_key
        self._attr_unique_id = f"{entry.entry_id}_{account_key}_balance"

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
            self._attr_name = custom_name
        else:
            raw_product = str(account.get("product_name") or "")
            if (
                entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_ENABLE_BANKING
                or account.get("blz") == "PSD2"
            ):
                product_name = normalize_psd2_product_name(
                    raw_product,
                    str(entry.data.get("eb_aspsp_name") or ""),
                    str(account.get("owner_name") or ""),
                )
            else:
                product_name = raw_product or "Account"
            self._attr_name = (
                product_name if via_id is not None else f"{product_name} {masked}"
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
    def native_value(self) -> float:
        """Return the current balance amount."""
        return float(self._account_data.get("balance", 0.0))

    @property
    def native_unit_of_measurement(self) -> str:
        """Return the account currency."""
        return str(self._account_data.get("currency", "EUR"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return comprehensive attributes matching official HA integration + extended fields."""
        acc = self._account_data
        txs = acc.get("transactions", [])
        bank_name = (
            self.coordinator.data.get("bank_name") if self.coordinator.data else None
        )

        masked_iban = mask_iban(acc.get("iban"))
        masked_acc_num = mask_iban(acc.get("account_number"))
        attrs = {
            ATTR_ACCOUNT: masked_iban if acc.get("iban") else masked_acc_num,
            ATTR_ACCOUNT_TYPE: "balance",
            ATTR_BANK: bank_name,
            ATTR_IBAN: masked_iban,
            ATTR_BIC: acc.get("bic"),
            ATTR_ACCOUNT_NUMBER: masked_acc_num,
            ATTR_SUBACCOUNT: acc.get("subaccount"),
            ATTR_BANK_CODE: acc.get("blz"),
            ATTR_PRODUCT_NAME: acc.get("product_name"),
            ATTR_OWNER_NAME: acc.get("owner_name"),
            ATTR_CURRENCY: acc.get("currency"),
            ATTR_BALANCE_DATE: acc.get("balance_date"),
            ATTR_STATUS: acc.get("status"),
            ATTR_TRANSACTION_COUNT: len(txs),
            ATTR_SCHEDULED_DEBITS_COUNT: acc.get("scheduled_debits_count", 0),
        }
        return {k: v for k, v in attrs.items() if v is not None}


class FinTSHoldingsAccountSensor(
    CoordinatorEntity[FinTSDataUpdateCoordinator], SensorEntity
):
    """Sensor tracking an investment portfolio / depot account with individual holdings."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_icon = "mdi:finance"

    def __init__(
        self,
        coordinator: FinTSDataUpdateCoordinator,
        entry: ConfigEntry,
        depot_key: str,
        version: str,
    ) -> None:
        """Initialize depot holdings sensor."""
        super().__init__(coordinator)
        self.entry = entry
        self.depot_key = depot_key
        self._attr_unique_id = f"{entry.entry_id}_{depot_key}_holdings"

        account = (
            coordinator.data.get("holdings_accounts", {}).get(depot_key, {})
            if coordinator.data
            else {}
        )
        acc_num = account.get("account_number") or depot_key
        custom_name = entry.data.get("account_names", {}).get(
            depot_key
        ) or entry.options.get("account_names", {}).get(depot_key)
        if custom_name:
            self._attr_name = custom_name
        else:
            prod = account.get("product_name") or "Depot"
            self._attr_name = f"{prod} {mask_iban(acc_num)}"

        via_id = (
            get_bank_device_id(coordinator.hass, entry, version)
            if coordinator.hass is not None
            else None
        )
        self._attr_device_info = get_account_device_info(
            entry,
            iban=account.get("iban") or depot_key,
            bic=account.get("bic"),
            bank_code=account.get("blz"),
            version=version,
            via_device_id=via_id,
        )

    @property
    def available(self) -> bool:
        """Return True if depot exists in coordinator data."""
        return (
            self.coordinator.data is not None
            and self.depot_key in self.coordinator.data.get("holdings_accounts", {})
        )

    @property
    def _depot_data(self) -> dict[str, Any]:
        """Return depot dictionary."""
        if not self.coordinator.data:
            return {}
        return self.coordinator.data.get("holdings_accounts", {}).get(
            self.depot_key, {}
        )

    @property
    def native_value(self) -> float:
        """Return total portfolio value."""
        return float(self._depot_data.get("total_value", 0.0))

    @property
    def native_unit_of_measurement(self) -> str:
        """Return currency."""
        return str(self._depot_data.get("currency", "EUR"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return attributes matching official FinTsHoldingsAccount + modern additions."""
        depot = self._depot_data
        holdings = depot.get("holdings", [])
        bank_name = (
            self.coordinator.data.get("bank_name") if self.coordinator.data else None
        )

        attributes: dict[str, Any] = {
            ATTR_ACCOUNT: mask_iban(depot.get("account_number") or self.depot_key),
            ATTR_ACCOUNT_TYPE: "holdings",
            ATTR_BANK: bank_name,
            ATTR_OWNER_NAME: depot.get("owner_name"),
            ATTR_PRODUCT_NAME: depot.get("product_name"),
            ATTR_HOLDINGS_COUNT: len(holdings),
            ATTR_HOLDINGS: holdings,
        }

        # 100% compatibility with official Home Assistant FinTsHoldingsAccount attributes format:
        # "<name> total", "<name> pieces", "<name> price"
        for h in holdings:
            name = h.get("name", "Holding")
            attributes[f"{name} total"] = h.get("total_value")
            attributes[f"{name} pieces"] = h.get("pieces")
            attributes[f"{name} price"] = h.get("market_value")
            if h.get("isin"):
                attributes[f"{name} isin"] = h.get("isin")
            if h.get("profit_loss") is not None:
                attributes[f"{name} profit_loss"] = h.get("profit_loss")
                attributes[f"{name} profit_loss_pct"] = h.get("profit_loss_percent")

        return attributes
