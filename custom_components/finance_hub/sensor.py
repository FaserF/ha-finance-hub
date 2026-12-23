"""Sensor platform for the FinTS Banking integration."""

from __future__ import annotations

import logging

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from .analytics_sensor import build_analytics_sensors
from .const import (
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
from .helpers import get_integration_version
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
from .sensor_fints import (
    FinTSAccountBalanceSensor,
    FinTSHoldingsAccountSensor,
    FinTSNetWorthSensor,
    FinTSTotalBalanceSensor,
    FinTSTotalHoldingsSensor,
)
from .traderepublic_coordinator import TradeRepublicNativeCoordinator

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "PLATFORM_SCHEMA",
    "FinTSAccountBalanceSensor",
    "FinTSHoldingsAccountSensor",
    "FinTSLastTransactionSensor",
    "FinTSNetWorthSensor",
    "FinTSTotalBalanceSensor",
    "FinTSTotalHoldingsSensor",
    "async_setup_entry",
    "async_setup_platform",
]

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
        from .providers.yahoo_watchlist import (
            YAHOO_WATCHLIST_KEY,
            YahooTickerSensor,
            YahooWatchlistCoordinator,
        )

        async_add_entities(build_analytics_sensors(None, entry, version, hass=hass))
        hub_coord = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub_coord is not None:
            async_add_entities(build_ai_insight_sensors(hub_coord))
        yahoo_coord = YahooWatchlistCoordinator(hass, entry)
        syms = yahoo_coord.symbols()
        if syms:
            hass.data.setdefault(DOMAIN, {})[YAHOO_WATCHLIST_KEY] = yahoo_coord
            entry.async_create_background_task(
                hass, yahoo_coord.async_refresh(), f"{DOMAIN}_yahoo_watchlist_init"
            )
            async_add_entities(
                [YahooTickerSensor(yahoo_coord, entry, sym, version) for sym in syms]
            )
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

    accounts = coordinator.data.get("accounts", {}) if coordinator.data else {}
    for key in accounts:
        entities.append(FinTSAccountBalanceSensor(coordinator, entry, key, version))
        entities.append(FinTSLastTransactionSensor(coordinator, entry, key, version))

    if not is_psd2:
        holdings_accounts = (
            coordinator.data.get("holdings_accounts", {}) if coordinator.data else {}
        )
        for key in holdings_accounts:
            entities.append(
                FinTSHoldingsAccountSensor(coordinator, entry, key, version)
            )

    async_add_entities(entities)
