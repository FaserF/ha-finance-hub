"""Tests for optional rate-limited Finanzfluss 42m backfill & MoneyManager history merge."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

from custom_components.finance_hub.const import DOMAIN
from custom_components.finance_hub.history_backfill import (
    backfill_historical_snapshots,
    merge_backfill_monthly_series,
)
from custom_components.finance_hub.providers import (
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
)


def test_finanzfluss_opt_in_backfill_rate_limit_and_dedup() -> None:
    """Finanzfluss backfill is opt-in, rate-limited (24h), and never duplicates existing months."""
    ff_coord = SimpleNamespace(
        connection_type=CONNECTION_TYPE_FINANZFLUSS,
        data={
            "cashflow_periods": [
                {
                    "month": "2024-01",
                    "income": 3000.0,
                    "expenses": 2000.0,
                    "savings": 1000.0,
                },
                {
                    "month": "2024-02",
                    "income": 3200.0,
                    "expenses": 1800.0,
                    "savings": 1400.0,
                },
            ]
        },
    )
    mm_coord = SimpleNamespace(
        connection_type=CONNECTION_TYPE_MONEYMANAGER,
        data={
            "data": {
                "asset_chart_data": {
                    "assetChartData": [{"month": "Jan 2026", "assetMoney": "240631.56"}]
                },
                "summary_prev_year": {
                    "monthly_breakdown": {
                        "2025-11": {"income": 3500.0, "expenses": 1900.0},
                    }
                },
            }
        },
    )
    hass = MagicMock()
    hass.data = {DOMAIN: {"ff1": ff_coord, "mm1": mm_coord}}

    store = SimpleNamespace(
        data={
            "snapshots": {"2026-01-01": {"date": "2026-01-01", "net_worth": 999999.0}}
        }
    )
    analytics = {
        "monthly_series": [{"month": "2024-02", "income": 5000.0, "expenses": 1000.0}]
    }

    # 1. Opt-in disabled -> Finanzfluss periods NOT merged, MoneyManager IS merged
    merge_backfill_monthly_series(analytics, hass, ff_backfill_enabled=False)
    months = {m["month"]: m for m in analytics["monthly_series"]}
    assert "2024-01" not in months
    assert months["2024-02"]["income"] == 5000.0
    assert months["2025-11"]["income"] == 3500.0

    # 2. Opt-in enabled -> 2024-01 added, 2024-02 NOT overwritten
    merge_backfill_monthly_series(analytics, hass, ff_backfill_enabled=True)
    months = {m["month"]: m for m in analytics["monthly_series"]}
    assert months["2024-01"]["income"] == 3000.0
    assert months["2024-02"]["income"] == 5000.0

    # 3. Snapshots backfill respects existing 2026-01-01 and sets ff_backfill_last_run
    backfill_historical_snapshots(
        hass,
        store,
        all_txs=[],
        own_ibans=set(),
        own_names=set(),
        portfolio={
            "total_net_worth": 100000.0,
            "total_cash": 10000.0,
            "total_depot": 90000.0,
        },
        ff_backfill_enabled=True,
    )
    assert store.data["snapshots"]["2026-01-01"]["net_worth"] == 999999.0
    assert "2024-01-01" in store.data["snapshots"]
    assert isinstance(store.data.get("ff_backfill_last_run"), str)
    # 4. Rate-limit guard: calling again within 24h does not re-run FF backfill
    first_ts = store.data["ff_backfill_last_run"]
    assert datetime.fromisoformat(first_ts).tzinfo == UTC
    backfill_historical_snapshots(
        hass,
        store,
        all_txs=[],
        own_ibans=set(),
        own_names=set(),
        portfolio={
            "total_net_worth": 100000.0,
            "total_cash": 10000.0,
            "total_depot": 90000.0,
        },
        ff_backfill_enabled=True,
    )
    assert store.data["ff_backfill_last_run"] == first_ts
