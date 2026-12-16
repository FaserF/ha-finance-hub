"""Legacy entity parity for migrated MoneyManager entries inside Finance Hub."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.components.button import ButtonEntity
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from ..const import DOMAIN
from .moneymanager import MoneyManagerCoordinator, safe_float


@dataclass(frozen=True)
class _MMMetricSpec:
    key: str
    name: str
    icon: str
    extractor: Callable[[dict[str, Any], MoneyManagerCoordinator], Any]
    unit: str | None = "EUR"
    device_class: SensorDeviceClass | None = SensorDeviceClass.MONETARY
    state_class: SensorStateClass | None = SensorStateClass.TOTAL
    enabled_default: bool = True


def _summary_val(data: dict[str, Any], section: str, field: str) -> float | None:
    return safe_float((data.get(section) or {}).get("summary", {}).get(field))


def _savings_rate(data: dict[str, Any], section: str) -> float | None:
    sd = (data.get(section) or {}).get("summary", {})
    inc = safe_float(sd.get("income"))
    out = safe_float(sd.get("outcome"))
    if inc is None or out is None or inc <= 0:
        return 0.0 if inc == 0 else None
    return round(((inc - out) / inc) * 100.0, 2)


_MM_SPECS: tuple[_MMMetricSpec, ...] = (
    _MMMetricSpec(
        "last_sync",
        "Last Sync",
        "mdi:clock-check-outline",
        lambda _d, c: c.last_sync,
        unit=None,
        device_class=getattr(SensorDeviceClass, "TIMESTAMP", None),
        state_class=None,
    ),
    _MMMetricSpec(
        "total_assets",
        "Total Assets",
        "mdi:cash-multiple",
        lambda d, _c: safe_float(
            (d.get("dashboard_data") or {}).get("assetSummary", {}).get("asset")
        ),
    ),
    _MMMetricSpec(
        "net_assets",
        "Net Assets",
        "mdi:piggy-bank",
        lambda d, _c: safe_float(
            (d.get("dashboard_data") or {}).get("assetSummary", {}).get("totalAsset")
        ),
    ),
    _MMMetricSpec(
        "debt",
        "Total Debt",
        "mdi:credit-card-minus",
        lambda d, _c: safe_float(
            (d.get("dashboard_data") or {}).get("assetSummary", {}).get("debt")
        ),
    ),
    _MMMetricSpec(
        "monthly_income",
        "Monthly Income",
        "mdi:trending-up",
        lambda d, _c: _summary_val(d, "summary_data", "income"),
    ),
    _MMMetricSpec(
        "monthly_expense",
        "Monthly Expense",
        "mdi:trending-down",
        lambda d, _c: _summary_val(d, "summary_data", "outcome"),
    ),
    _MMMetricSpec(
        "monthly_balance",
        "Monthly Balance",
        "mdi:scale-balance",
        lambda d, _c: _summary_val(d, "summary_data", "sum"),
    ),
    _MMMetricSpec(
        "monthly_savings_rate",
        "Monthly Savings Rate",
        "mdi:percent",
        lambda d, _c: _savings_rate(d, "summary_data"),
        unit="%",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    _MMMetricSpec(
        "prev_month_income",
        "Previous Month Income",
        "mdi:trending-up",
        lambda d, _c: _summary_val(d, "summary_prev_month", "income"),
    ),
    _MMMetricSpec(
        "prev_month_expense",
        "Previous Month Expense",
        "mdi:trending-down",
        lambda d, _c: _summary_val(d, "summary_prev_month", "outcome"),
    ),
    _MMMetricSpec(
        "prev_month_balance",
        "Previous Month Balance",
        "mdi:scale-balance",
        lambda d, _c: _summary_val(d, "summary_prev_month", "sum"),
    ),
    _MMMetricSpec(
        "prev_month_savings_rate",
        "Previous Month Savings Rate",
        "mdi:percent",
        lambda d, _c: _savings_rate(d, "summary_prev_month"),
        unit="%",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    _MMMetricSpec(
        "yearly_income",
        "Yearly Income",
        "mdi:calendar-arrow-right",
        lambda d, _c: _summary_val(d, "summary_current_year", "income"),
    ),
    _MMMetricSpec(
        "yearly_expense",
        "Yearly Expense",
        "mdi:calendar-arrow-left",
        lambda d, _c: _summary_val(d, "summary_current_year", "outcome"),
    ),
    _MMMetricSpec(
        "yearly_balance",
        "Yearly Balance",
        "mdi:scale-balance",
        lambda d, _c: _summary_val(d, "summary_current_year", "sum"),
    ),
    _MMMetricSpec(
        "yearly_savings_rate",
        "Yearly Savings Rate",
        "mdi:percent",
        lambda d, _c: _savings_rate(d, "summary_current_year"),
        unit="%",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    _MMMetricSpec(
        "prev_year_income",
        "Previous Year Income",
        "mdi:calendar-arrow-right",
        lambda d, _c: _summary_val(d, "summary_prev_year", "income"),
    ),
    _MMMetricSpec(
        "prev_year_expense",
        "Previous Year Expense",
        "mdi:calendar-arrow-left",
        lambda d, _c: _summary_val(d, "summary_prev_year", "outcome"),
    ),
    _MMMetricSpec(
        "prev_year_balance",
        "Previous Year Balance",
        "mdi:scale-balance",
        lambda d, _c: _summary_val(d, "summary_prev_year", "sum"),
    ),
    _MMMetricSpec(
        "prev_year_savings_rate",
        "Previous Year Savings Rate",
        "mdi:percent",
        lambda d, _c: _savings_rate(d, "summary_prev_year"),
        unit="%",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    _MMMetricSpec(
        "cash_expense",
        "Monthly Cash Expense",
        "mdi:cash",
        lambda d, _c: _summary_val(d, "summary_data", "cash"),
    ),
    _MMMetricSpec(
        "card_expense",
        "Monthly Card Expense",
        "mdi:credit-card",
        lambda d, _c: _summary_val(d, "summary_data", "card"),
    ),
    _MMMetricSpec(
        "recent_transactions",
        "Recent Transactions",
        "mdi:format-list-bulleted",
        lambda d, _c: len(d.get("transactions") or []),
        unit="transactions",
        device_class=None,
        state_class=None,
        enabled_default=False,
    ),
    _MMMetricSpec(
        "account_book",
        "Account Book",
        "mdi:book-open-variant",
        lambda d, _c: (
            (d.get("init_data") or {}).get("initData", {}).get("mbName", "MoneyManager")
        ),
        unit=None,
        device_class=None,
        state_class=None,
        enabled_default=False,
    ),
)


def _mm_device_info(
    coordinator: MoneyManagerCoordinator, entry: ConfigEntry
) -> DeviceInfo:
    host = entry.options.get("host", entry.data.get("host", "127.0.0.1"))
    book = (
        (coordinator.data or {}).get("init_data", {}).get("initData", {}).get("mbName")
    )
    name = f"MoneyManager ({book})" if book else f"MoneyManager ({host})"
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=name,
        manufacturer="Realbyte",
        model="Money Manager PC Server",
        sw_version="v3.3.0 (PC Manager)",
        configuration_url=coordinator.client.base_url,
    )


class MoneyManagerMetricSensor(
    CoordinatorEntity[MoneyManagerCoordinator], SensorEntity
):
    """Metric sensor mirroring legacy ha-moneymanager sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MoneyManagerCoordinator,
        entry: ConfigEntry,
        spec: _MMMetricSpec,
    ) -> None:
        super().__init__(coordinator)
        self._spec = spec
        self._attr_unique_id = f"{entry.entry_id}_{spec.key}"
        self._attr_name = spec.name
        self._attr_icon = spec.icon
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_device_class = spec.device_class
        self._attr_state_class = spec.state_class
        self._attr_entity_registry_enabled_default = spec.enabled_default
        self._attr_device_info = _mm_device_info(coordinator, entry)

    @property
    def available(self) -> bool:
        """Return True whenever MoneyManager coordinator has data."""
        return self.coordinator.data is not None

    @property
    def native_value(self) -> Any:
        val = self._spec.extractor(self.coordinator.data or {}, self.coordinator)
        if val is None and self._spec.state_class is not None:
            return 0 if self._spec.unit is None else 0.0
        return val

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "last_sync": (
                self.coordinator.last_sync.isoformat()
                if self.coordinator.last_sync
                else "Never"
            ),
            "server_available": self.coordinator.server_available,
        }


class MoneyManagerAccountSensor(
    CoordinatorEntity[MoneyManagerCoordinator], SensorEntity
):
    """Per-account balance sensor from MoneyManager assetRatio / debtRatio."""

    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "EUR"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(
        self,
        coordinator: MoneyManagerCoordinator,
        entry: ConfigEntry,
        account_name: str,
        *,
        is_debt: bool = False,
    ) -> None:
        super().__init__(coordinator)
        self._account_name = account_name
        self._is_debt = is_debt
        slug = account_name.lower().replace(" ", "_").replace("/", "_")
        self._attr_unique_id = f"{entry.entry_id}_account_{slug}"
        self._attr_name = account_name
        self._attr_icon = "mdi:credit-card" if is_debt else "mdi:wallet"
        self._attr_device_info = _mm_device_info(coordinator, entry)

    @property
    def native_value(self) -> float | None:
        dash = (self.coordinator.data or {}).get("dashboard_data") or {}
        items = dash.get("debtRatio" if self._is_debt else "assetRatio") or []
        for item in items:
            if item.get("assetName") == self._account_name:
                return safe_float(item.get("assetMoney"))
        return None


class MoneyManagerServerBinarySensor(
    CoordinatorEntity[MoneyManagerCoordinator], BinarySensorEntity
):
    """Connectivity binary sensor for MoneyManager local server."""

    _attr_has_entity_name = True
    _attr_name = "Server Connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(
        self, coordinator: MoneyManagerCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_server_status"
        self._attr_device_info = _mm_device_info(coordinator, entry)

    @property
    def is_on(self) -> bool:
        return self.coordinator.server_available


class MoneyManagerUpdateButton(
    CoordinatorEntity[MoneyManagerCoordinator], ButtonEntity
):
    """Button to trigger an immediate MoneyManager sync."""

    _attr_has_entity_name = True
    _attr_name = "Update Data Now"
    _attr_icon = "mdi:sync"

    def __init__(
        self, coordinator: MoneyManagerCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_update_data_now"
        self._attr_device_info = _mm_device_info(coordinator, entry)

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()
        if not self.coordinator.server_available and self.hass is not None:

            @callback
            def _schedule_retry(_now: Any) -> None:
                self.hass.async_create_task(self.coordinator.async_request_refresh())

            async_call_later(self.hass, 10, _schedule_retry)


def build_moneymanager_sensors(
    coordinator: MoneyManagerCoordinator, entry: ConfigEntry
) -> list[SensorEntity]:
    """Build all MoneyManager sensors for a config entry."""
    entities: list[SensorEntity] = [
        MoneyManagerMetricSensor(coordinator, entry, spec) for spec in _MM_SPECS
    ]
    dash = (coordinator.data or {}).get("dashboard_data") or {}
    for item in dash.get("assetRatio") or []:
        if item.get("assetName"):
            entities.append(
                MoneyManagerAccountSensor(
                    coordinator, entry, str(item["assetName"]), is_debt=False
                )
            )
    for item in dash.get("debtRatio") or []:
        if item.get("assetName"):
            entities.append(
                MoneyManagerAccountSensor(
                    coordinator, entry, str(item["assetName"]), is_debt=True
                )
            )
    return entities
