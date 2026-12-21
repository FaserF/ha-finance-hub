"""Portfolio and cashflow analytics sensors for the FinTS integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .analytics_sensor_descriptions import (
    ANALYTICS_SENSOR_DESCRIPTIONS,
    FinTSAnalyticsSensorDescription,
    _mover_attrs,
    _mover_label,
)
from .const import CONF_ENABLE_GRANULAR_ENTITIES, DOMAIN
from .hub_coordinator import (
    HUB_COORDINATOR_KEY,
    HUB_ENTITIES_ADDED_KEY,
    FinTSPortfolioHubCoordinator,
)
from .macro_client import build_macro_sensor_descriptions

__all__ = [
    "ANALYTICS_SENSOR_DESCRIPTIONS",
    "FinTSAnalyticsSensor",
    "FinTSAnalyticsSensorDescription",
    "FinTSGranularPositionSensor",
    "FinTSPortfolioPerformanceRiskSensor",
    "FinTSPortfolioXRaySensor",
    "_mover_attrs",
    "_mover_label",
    "build_analytics_sensors",
    "get_portfolio_hub_device_info",
]


def get_portfolio_hub_device_info(
    version: str = "",
    configuration_url: str | None = "homeassistant://navigate/finance-hub?tab=settings",
) -> DeviceInfo:
    """Return DeviceInfo for the central Finance & Banking Hub device."""
    return DeviceInfo(
        identifiers={(DOMAIN, "portfolio_hub")},
        name="Finance & Banking Hub",
        manufacturer="FaserF",
        model="Finance & Banking Hub",
        configuration_url=configuration_url
        or "homeassistant://navigate/finance-hub?tab=settings",
    )


class FinTSAnalyticsSensor(
    CoordinatorEntity[FinTSPortfolioHubCoordinator], SensorEntity
):
    """Sensor exposing aggregated multi-broker portfolio or cashflow KPIs."""

    entity_description: FinTSAnalyticsSensorDescription

    def __init__(
        self,
        coordinator: FinTSPortfolioHubCoordinator,
        version: str,
        description: FinTSAnalyticsSensorDescription,
    ) -> None:
        """Initialize the analytics sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"portfolio_hub_{description.key}"
        self._attr_device_info = get_portfolio_hub_device_info(
            version, getattr(coordinator, "ui_url", None)
        )

    @property
    def available(self) -> bool:
        """Return True whenever Hub coordinator has data."""
        return self.coordinator.data is not None

    @property
    def native_value(self) -> float | int | str | None:
        """Return the current sensor value."""
        if not self.coordinator.data:
            return None
        val = self.entity_description.value_fn(self.coordinator.data)
        if val is None and self.entity_description.state_class is not None:
            return (
                0 if self.entity_description.native_unit_of_measurement is None else 0.0
            )
        return val

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional analytics attributes without null values."""
        if not self.coordinator.data or not self.entity_description.attrs_fn:
            return {}
        raw = self.entity_description.attrs_fn(self.coordinator.data)
        return {k: v for k, v in raw.items() if v is not None}


class FinTSGranularPositionSensor(
    CoordinatorEntity[FinTSPortfolioHubCoordinator], SensorEntity
):
    """Optional per-position sensor (disabled by default)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: FinTSPortfolioHubCoordinator,
        version: str,
        position_id: str,
        position_name: str,
    ) -> None:
        """Initialize a per-position sensor."""
        super().__init__(coordinator)
        self._position_id = position_id
        self._attr_unique_id = f"portfolio_hub_pos_{position_id}"
        self._attr_name = f"Position {position_name}"
        self._attr_device_info = get_portfolio_hub_device_info(
            version, getattr(coordinator, "ui_url", None)
        )

    def _find_position(self) -> dict[str, Any] | None:
        positions = (
            self.coordinator.data.get("portfolio", {}).get("all_positions", [])
            if self.coordinator.data
            else []
        )
        for pos in positions:
            if pos.get("id") == self._position_id:
                return pos
        return None

    @property
    def native_value(self) -> float | None:
        """Return current market value of the position."""
        pos = self._find_position()
        return float(pos.get("market_value") or 0.0) if pos else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return full position metadata."""
        return self._find_position() or {}


class FinTSPortfolioXRaySensor(
    CoordinatorEntity[FinTSPortfolioHubCoordinator], SensorEntity
):
    """Disabled-by-default Wealth Hub sensor exposing ETF/Stock X-Ray breakdown."""

    _attr_has_entity_name = True
    _attr_entity_registry_enabled_default = False
    _attr_name = "Portfolio X-Ray"
    _attr_icon = "mdi:chart-donut-variant"
    _attr_native_unit_of_measurement = "%"

    def __init__(self, coordinator: FinTSPortfolioHubCoordinator, version: str) -> None:
        """Initialize the Portfolio X-Ray sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{DOMAIN}_hub_portfolio_xray"
        self._attr_device_info = get_portfolio_hub_device_info(version)

    @property
    def available(self) -> bool:
        """Return True if X-Ray data is computed."""
        return bool(
            self.coordinator.data
            and self.coordinator.data.get("xray", {}).get("enabled")
        )

    @property
    def native_value(self) -> float | None:
        """Return 100.0 when X-Ray coverage is active."""
        if not self.available:
            return None
        return 100.0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return per-depot X-Ray dimensions (asset_classes, regions, countries, sectors, currencies, volatility)."""
        if not self.coordinator.data:
            return {}
        xray = self.coordinator.data.get("xray", {})
        return {
            "depots": xray.get("depots", ["all"]),
            "by_depot": xray.get("by_depot", {}),
        }


class FinTSPortfolioPerformanceRiskSensor(
    CoordinatorEntity[FinTSPortfolioHubCoordinator], SensorEntity
):
    """Disabled-by-default Wealth Hub sensor exposing TTWROR, IZF, Volatility, Sharpe & Max Drawdown."""

    _attr_has_entity_name = True
    _attr_entity_registry_enabled_default = False
    _attr_name = "Portfolio Performance & Risk"
    _attr_icon = "mdi:chart-bell-curve-cumulative"
    _attr_native_unit_of_measurement = "%"

    def __init__(self, coordinator: FinTSPortfolioHubCoordinator, version: str) -> None:
        """Initialize the Portfolio Performance & Risk sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{DOMAIN}_hub_portfolio_performance_risk"
        self._attr_device_info = get_portfolio_hub_device_info(version)

    @property
    def available(self) -> bool:
        """Return True if performance/risk data is computed."""
        return bool(
            self.coordinator.data
            and self.coordinator.data.get("xray", {}).get("enabled")
        )

    @property
    def native_value(self) -> float | None:
        """Return TTWROR %."""
        if not self.available:
            return None
        return float(
            self.coordinator.data.get("xray", {})
            .get("performance", {})
            .get("ttwror_pct", 0.0)
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return TTWROR, IZF/MWR, Volatility, Sharpe, Max Drawdown & Timeframes."""
        if not self.coordinator.data:
            return {}
        return dict(self.coordinator.data.get("xray", {}).get("performance", {}))


def build_analytics_sensors(
    _coordinator: Any,
    entry: ConfigEntry,
    version: str,
    hass: Any = None,
) -> list[SensorEntity]:
    """Create central Wealth & Portfolio Hub sensors once across all FinTS entries."""
    if hass is None:
        hass = (
            entry._hass
            if hasattr(entry, "_hass")
            else getattr(_coordinator, "hass", None)
        )
    if hass is None:
        return []
    domain_data = hass.data.get(DOMAIN, {})
    if domain_data.get(HUB_ENTITIES_ADDED_KEY):
        return []
    hub_coord: FinTSPortfolioHubCoordinator | None = domain_data.get(
        HUB_COORDINATOR_KEY
    )
    if hub_coord is None:
        return []

    domain_data[HUB_ENTITIES_ADDED_KEY] = True
    entities: list[SensorEntity] = [
        FinTSAnalyticsSensor(hub_coord, version, desc)
        for desc in (
            *ANALYTICS_SENSOR_DESCRIPTIONS,
            *build_macro_sensor_descriptions(FinTSAnalyticsSensorDescription),
        )
    ]
    entities.extend(
        [
            FinTSPortfolioXRaySensor(hub_coord, version),
            FinTSPortfolioPerformanceRiskSensor(hub_coord, version),
        ]
    )
    if entry.options.get(CONF_ENABLE_GRANULAR_ENTITIES, False) and hub_coord.data:
        seen: set[str] = set()
        for pos in hub_coord.data.get("portfolio", {}).get("all_positions", []):
            pid = str(pos.get("id") or "")
            if pid and pid not in seen:
                seen.add(pid)
                entities.append(
                    FinTSGranularPositionSensor(
                        hub_coord,
                        version,
                        pid,
                        str(pos.get("name") or pid),
                    )
                )
    return entities
