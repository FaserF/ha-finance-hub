"""Portfolio and cashflow analytics sensors for the FinTS integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_ENABLE_GRANULAR_ENTITIES, DOMAIN
from .hub_coordinator import (
    HUB_COORDINATOR_KEY,
    HUB_ENTITIES_ADDED_KEY,
    FinTSPortfolioHubCoordinator,
)
from .macro_client import build_macro_sensor_descriptions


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


@dataclass(frozen=True, kw_only=True)
class FinTSAnalyticsSensorDescription(SensorEntityDescription):
    """Describe an aggregated portfolio or cashflow sensor."""

    value_fn: Callable[[dict[str, Any]], float | int | str | None]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


def _mover_label(mover: dict[str, Any] | None) -> str:
    if not mover:
        return "None"
    name = str(mover.get("name") or mover.get("ticker") or "Unknown")
    pct = float(mover.get("profit_loss_percent") or 0.0)
    sign = "+" if pct >= 0 else ""
    return f"{name} ({sign}{pct:.2f}%)"


def _mover_attrs(
    mover: dict[str, Any] | None,
    ranked_list: list[dict[str, Any]],
    list_key: str,
) -> dict[str, Any]:
    attrs: dict[str, Any] = {list_key: ranked_list}
    if mover:
        attrs.update(
            {
                "name": mover.get("name"),
                "isin": mover.get("isin"),
                "ticker": mover.get("ticker"),
                "broker": mover.get("broker"),
                "market_value": mover.get("market_value"),
                "profit_loss": mover.get("profit_loss"),
                "profit_loss_percent": mover.get("profit_loss_percent"),
            }
        )
    return attrs


ANALYTICS_SENSOR_DESCRIPTIONS: tuple[FinTSAnalyticsSensorDescription, ...] = (
    FinTSAnalyticsSensorDescription(
        key="aggregated_net_worth",
        name="Aggregated Net Worth",
        icon="mdi:finance",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("portfolio", {}).get("total_net_worth"),
        attrs_fn=lambda d: {
            "by_broker": d.get("portfolio", {}).get("by_broker", {}),
            "external_brokers": d.get("portfolio", {}).get("external_brokers", {}),
            "etfs_total": d.get("portfolio", {}).get("etfs_total"),
            "stocks_total": d.get("portfolio", {}).get("stocks_total"),
            "crypto_total": d.get("portfolio", {}).get("crypto_total"),
            "total_cash": d.get("portfolio", {}).get("total_cash"),
            "total_depot": d.get("portfolio", {}).get("total_depot"),
            "daily_history_30d": d.get("snapshots_30d", []),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="aggregated_cash_total",
        name="Total Cash & Savings",
        icon="mdi:cash-multiple",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("portfolio", {}).get("total_cash"),
        attrs_fn=lambda d: {
            "girokonto_total": d.get("portfolio", {}).get("girokonto_total"),
            "tagesgeld_total": d.get("portfolio", {}).get("tagesgeld_total"),
            "festgeld_total": d.get("portfolio", {}).get("festgeld_total"),
            "verrechnungskonto_total": d.get("portfolio", {}).get(
                "verrechnungskonto_total"
            ),
            "ecb_deposit_rate": d.get("portfolio", {}).get("ecb_deposit_rate"),
            "expected_annual_interest": d.get("portfolio", {}).get(
                "expected_annual_interest"
            ),
            "expected_monthly_interest": d.get("portfolio", {}).get(
                "expected_monthly_interest"
            ),
            "weighted_cash_interest_rate": d.get("portfolio", {}).get(
                "weighted_cash_interest_rate"
            ),
            "real_cash_yield_percent": d.get("portfolio", {}).get(
                "real_cash_yield_percent"
            ),
            "cash_accounts": d.get("portfolio", {}).get("cash_accounts", []),
            "external_brokers": d.get("portfolio", {}).get("external_brokers", {}),
            "deduplicated_accounts": d.get("portfolio", {}).get(
                "deduplicated_accounts", []
            ),
            "provider_status": d.get("portfolio", {}).get("provider_status", {}),
            "manual_accounts": d.get("manual_accounts", {}),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="expected_annual_interest",
        name="Projected Annual Interest",
        icon="mdi:percent-outline",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("portfolio", {}).get("expected_annual_interest"),
        attrs_fn=lambda d: {
            "expected_monthly_interest": d.get("portfolio", {}).get(
                "expected_monthly_interest"
            ),
            "weighted_cash_interest_rate": d.get("portfolio", {}).get(
                "weighted_cash_interest_rate"
            ),
            "real_cash_yield_percent": d.get("portfolio", {}).get(
                "real_cash_yield_percent"
            ),
            "ecb_deposit_rate": d.get("portfolio", {}).get("ecb_deposit_rate"),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="aggregated_depot_total",
        name="Aggregated Depot Value",
        icon="mdi:chart-line",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("portfolio", {}).get("total_depot"),
        attrs_fn=lambda d: {
            "by_broker": d.get("portfolio", {}).get("by_broker", {}),
            "total_invested": d.get("portfolio", {}).get("total_invested"),
            "unrealized_pnl": d.get("portfolio", {}).get("unrealized_pnl"),
            "unrealized_pnl_percent": d.get("portfolio", {}).get(
                "unrealized_pnl_percent"
            ),
            "positions_count": d.get("portfolio", {}).get("positions_count"),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="etfs_total",
        name="ETFs Total Value",
        icon="mdi:chart-pie",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("portfolio", {}).get("etfs_total"),
        attrs_fn=lambda d: {
            "positions": [
                p
                for p in d.get("portfolio", {}).get("all_positions", [])
                if p.get("asset_class") == "etf"
            ],
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="stocks_total",
        name="Stocks Total Value",
        icon="mdi:chart-areaspline",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("portfolio", {}).get("stocks_total"),
        attrs_fn=lambda d: {
            "positions": [
                p
                for p in d.get("portfolio", {}).get("all_positions", [])
                if p.get("asset_class") == "stock"
            ],
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="crypto_total",
        name="Crypto Total Value",
        icon="mdi:bitcoin",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("portfolio", {}).get("crypto_total"),
        attrs_fn=lambda d: {
            "positions": [
                p
                for p in d.get("portfolio", {}).get("all_positions", [])
                if p.get("asset_class") == "crypto"
            ],
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="monthly_income",
        name="Income (30d)",
        icon="mdi:cash-plus",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("analytics", {}).get("monthly_income"),
        attrs_fn=lambda d: {
            "window": d.get("analytics", {}).get("window"),
            "current_month_income": d.get("analytics", {}).get("current_month_income"),
            "excluded_internal_transfers": d.get("analytics", {}).get(
                "excluded_internal_transfers"
            ),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="monthly_expenses",
        name="Expenses (30d)",
        icon="mdi:cash-minus",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("analytics", {}).get("monthly_expenses"),
        attrs_fn=lambda d: {
            "window": d.get("analytics", {}).get("window"),
            "current_month_expenses": d.get("analytics", {}).get(
                "current_month_expenses"
            ),
            "by_category": d.get("analytics", {}).get("by_category", {}),
            "excluded_internal_transfers": d.get("analytics", {}).get(
                "excluded_internal_transfers"
            ),
            "recent_transactions": d.get("analytics", {}).get(
                "recent_transactions", []
            ),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="monthly_balance",
        name="Net Cashflow (30d)",
        icon="mdi:scale-balance",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("analytics", {}).get("monthly_balance"),
    ),
    FinTSAnalyticsSensorDescription(
        key="monthly_savings_rate",
        name="Savings Rate (30d)",
        icon="mdi:piggy-bank",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="%",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("analytics", {}).get("monthly_savings_rate"),
    ),
    FinTSAnalyticsSensorDescription(
        key="top_stock",
        name="Top Stock",
        icon="mdi:trending-up",
        entity_registry_enabled_default=True,
        value_fn=lambda d: _mover_label(d.get("portfolio", {}).get("top_stock")),
        attrs_fn=lambda d: _mover_attrs(
            d.get("portfolio", {}).get("top_stock"),
            d.get("portfolio", {}).get("top_5_stocks", []),
            "top_5",
        ),
    ),
    FinTSAnalyticsSensorDescription(
        key="flop_stock",
        name="Flop Stock",
        icon="mdi:trending-down",
        entity_registry_enabled_default=True,
        value_fn=lambda d: _mover_label(d.get("portfolio", {}).get("flop_stock")),
        attrs_fn=lambda d: _mover_attrs(
            d.get("portfolio", {}).get("flop_stock"),
            d.get("portfolio", {}).get("flop_5_stocks", []),
            "flop_5",
        ),
    ),
    # Niche entities: disabled by default to avoid clutter for most users
    FinTSAnalyticsSensorDescription(
        key="inflation_adjusted_net_worth",
        name="Inflation-Adjusted Net Worth",
        icon="mdi:cash-clock",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.get("portfolio", {}).get("inflation_adjusted_net_worth"),
        attrs_fn=lambda d: {
            "inflation_rate": d.get("portfolio", {}).get("inflation_rate"),
            "inflation_source": d.get("inflation_source"),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="budget_total_remaining",
        name="Budget Remaining",
        icon="mdi:wallet-plus",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("analytics", {}).get("budget_total_remaining"),
        attrs_fn=lambda d: {
            "limit": d.get("analytics", {}).get("budget_total_limit"),
            "spent": d.get("analytics", {}).get("budget_total_spent"),
            "buckets": d.get("analytics", {}).get("budget_buckets", {}),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="subscriptions_monthly_cost",
        name="Subscriptions Monthly Cost",
        icon="mdi:repeat",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.get("analytics", {}).get("subscriptions_monthly_cost"),
        attrs_fn=lambda d: {
            "count": d.get("analytics", {}).get("subscriptions_count", 0),
            "subscriptions": d.get("analytics", {}).get("subscriptions", []),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="aggregated_transaction_count",
        name="Tracked Transactions Count",
        icon="mdi:counter",
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.get("analytics", {}).get("total_transaction_count"),
        attrs_fn=lambda d: {
            "window_count": d.get("analytics", {}).get("month_transaction_count"),
        },
    ),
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
