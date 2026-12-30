"""Entity descriptions and mover formatting helpers for analytics sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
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
            "etc_total": d.get("portfolio", {}).get("etc_total"),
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
            "bargeld_total": d.get("portfolio", {}).get("bargeld_total"),
            "receivable_total": d.get("portfolio", {}).get("receivable_total"),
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
        key="etc_total",
        name="ETCs & Commodities Total Value",
        icon="mdi:gold",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: d.get("portfolio", {}).get("etc_total"),
        attrs_fn=lambda d: {
            "positions": [
                p
                for p in d.get("portfolio", {}).get("all_positions", [])
                if p.get("asset_class") == "etc"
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
    FinTSAnalyticsSensorDescription(
        key="payday_forecast",
        name="Payday Forecast Balance",
        icon="mdi:cash-clock",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="EUR",
        entity_registry_enabled_default=True,
        value_fn=lambda d: (d.get("plus") or {}).get("payday_cycle", {}).get("projected_balance_at_payday"),
        attrs_fn=lambda d: {
            k: (d.get("plus") or {}).get("payday_cycle", {}).get(k)
            for k in ("next_payday", "days_until_payday", "daily_pace_90d", "free_to_spend", "pattern_description_en")
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="unclear_transactions_count",
        name="Unclear Transactions Review Count",
        icon="mdi:help-circle-outline",
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=True,
        value_fn=lambda d: int((d.get("unclear_queue") or {}).get("total_count") or 0),
        attrs_fn=lambda d: {
            "uncertain_transfers": len((d.get("unclear_queue") or {}).get("uncertain_transfers") or []),
            "uncategorized_merchants": len((d.get("unclear_queue") or {}).get("uncategorized_merchants") or []),
        },
    ),
    FinTSAnalyticsSensorDescription(
        key="next_cancellation_deadline_days",
        name="Next Contract Cancellation Deadline",
        icon="mdi:calendar-clock",
        native_unit_of_measurement="d",
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=True,
        value_fn=lambda d: min(
            (
                int(c["days_until_cancellation"])
                for c in (d.get("contracts_lifecycle") or [])
                if c.get("status") == "confirmed"
                and c.get("days_until_cancellation") is not None
                and int(c["days_until_cancellation"]) >= 0
            ),
            default=None,
        ),
    ),
)
