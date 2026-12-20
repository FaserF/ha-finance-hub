"""Home Assistant sensors exposing Finance Hub AI forecasts, Year-in-Review, and anomalies."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .analytics_sensor import get_portfolio_hub_device_info
from .hub_coordinator import FinTSPortfolioHubCoordinator


class _BaseFinanceAiSensor(
    CoordinatorEntity[FinTSPortfolioHubCoordinator], SensorEntity
):
    """Base entity for Finance Hub AI insight sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        hub: FinTSPortfolioHubCoordinator,
        key: str,
        name: str,
        icon: str,
        unit: str | None = None,
        device_class: SensorDeviceClass | None = None,
    ) -> None:
        super().__init__(hub)
        self._hub = hub
        self._key = key
        self._attr_unique_id = f"finance_hub_ai_{key}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_device_info = get_portfolio_hub_device_info()

    def _bucket(self) -> dict[str, Any]:
        return dict(
            (self._hub.history_store.data.get("ai_insights") or {}).get(self._key) or {}
        )


class FinanceHubAiForecastSensor(_BaseFinanceAiSensor):
    """12-month cashflow & depot projection sensor."""

    def __init__(self, hub: FinTSPortfolioHubCoordinator) -> None:
        super().__init__(
            hub,
            "forecast",
            "AI Forecast (12m Savings)",
            "mdi:chart-line",
            "EUR",
            SensorDeviceClass.MONETARY,
        )

    @property
    def native_value(self) -> float | None:
        val = self._bucket().get("projected_12m_savings")
        return round(float(val), 2) if val is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._bucket()


class FinanceHubAiYearInReviewSensor(_BaseFinanceAiSensor):
    """Annual Year-in-Review (Jahresrückblick) & YoY comparison sensor."""

    def __init__(self, hub: FinTSPortfolioHubCoordinator) -> None:
        super().__init__(hub, "yoy", "AI Year in Review", "mdi:calendar-star", "%")

    @property
    def native_value(self) -> float | None:
        val = self._bucket().get("savings_rate_pct")
        return round(float(val), 1) if val is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._bucket()


class FinanceHubAiAnomaliesSensor(_BaseFinanceAiSensor):
    """Spending outlier & anomaly detection sensor."""

    def __init__(self, hub: FinTSPortfolioHubCoordinator) -> None:
        super().__init__(hub, "anomalies", "AI Anomalies", "mdi:alert-circle-outline")

    @property
    def native_value(self) -> int:
        return int(self._bucket().get("count") or 0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._bucket()


def build_ai_insight_sensors(hub: FinTSPortfolioHubCoordinator) -> list[SensorEntity]:
    """Build the 3 Finance Hub AI insight sensors."""
    return [
        FinanceHubAiForecastSensor(hub),
        FinanceHubAiYearInReviewSensor(hub),
        FinanceHubAiAnomaliesSensor(hub),
    ]
