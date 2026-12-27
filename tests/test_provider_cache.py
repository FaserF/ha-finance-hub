"""Tests for ProviderCacheManager, snapshot dip guard, repair, and Finanzfluss discovery."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from custom_components.finance_hub.discovery import _collect_finanzfluss
from custom_components.finance_hub.history_backfill import backfill_historical_snapshots
from custom_components.finance_hub.provider_cache import (
    ProviderCacheManager,
    repair_corrupted_snapshots,
)


def test_repair_corrupted_snapshots_interpolates_outage_dip() -> None:
    """Single-day >35% outage dip that rebounds is repaired via linear interpolation."""
    snaps = {
        "2026-12-14": {
            "date": "2026-12-14",
            "net_worth": 461137.31,
            "total_cash": 14541.77,
            "total_depot": 446595.54,
        },
        "2026-12-15": {
            "date": "2026-12-15",
            "net_worth": 21471.34,
            "total_cash": 14378.92,
            "total_depot": 7092.42,
        },
        "2026-12-16": {
            "date": "2026-12-16",
            "net_worth": 450819.80,
            "total_cash": 6807.77,
            "total_depot": 444012.03,
        },
    }
    repaired = repair_corrupted_snapshots(snaps)
    assert repaired == 1
    assert snaps["2026-12-15"]["interpolated"] is True
    assert 450000.0 <= snaps["2026-12-15"]["net_worth"] <= 462000.0


def test_lkg_cache_fallback_and_dip_guard() -> None:
    """ProviderCacheManager restores LKG data when a broker goes offline and blocks dips."""
    store_data: dict = {}
    mgr1 = ProviderCacheManager(store_data)
    live_ext = {
        "brokers": {
            "finanzfluss": {
                "cash": 16000.0,
                "depot_value": 445000.0,
                "positions_count": 4,
                "stale": False,
            }
        },
        "accounts": [{"id": "ff_1", "broker": "Finanzfluss", "balance": 16000.0}],
        "positions": [
            {"name": "MSCI World", "broker": "Finanzfluss", "market_value": 445000.0}
        ],
        "total_cash": 16000.0,
        "total_depot": 445000.0,
    }
    resolved1 = mgr1.resolve_external_brokers(live_ext)
    assert resolved1["total_depot"] == 445000.0
    assert mgr1.degraded_providers == []

    # Simulate Finanzfluss temporarily returning empty/vanished on next poll
    mgr2 = ProviderCacheManager(store_data)
    resolved2 = mgr2.resolve_external_brokers(
        {
            "brokers": {},
            "accounts": [],
            "positions": [],
            "total_cash": 0.0,
            "total_depot": 0.0,
        }
    )
    assert resolved2["total_depot"] == 445000.0
    assert resolved2["total_cash"] == 16000.0
    assert len(mgr2.degraded_providers) == 1
    assert resolved2["brokers"]["finanzfluss"]["stale"] is True

    # Dip guard prevents overwriting healthy today snapshot when unrecovered provider fails
    mgr3 = ProviderCacheManager({})
    mgr3.degraded_providers = [
        {"name": "Finanzfluss", "reason": "unavailable_no_cache", "cached_at": ""}
    ]
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    assert (
        mgr3.should_record_snapshot(
            {today: {"date": today, "net_worth": 460000.0}}, 20000.0
        )
        is False
    )


def test_collect_finanzfluss_does_not_skip_when_trading_mode_unset() -> None:
    """_collect_finanzfluss must collect accounts even when entry.data has no trading_mode."""
    ff_entry = SimpleNamespace(
        entry_id="ff_entry_1",
        disabled_by=None,
        data={"connection_type": "native_finanzfluss", "email": "test@example.com"},
    )
    coord = SimpleNamespace(
        last_update_success=True,
        data={
            "accounts": [
                {
                    "name": "Giro",
                    "bank_name": "ING",
                    "balance": 5000.0,
                    "is_depot": False,
                },
                {
                    "name": "Depot",
                    "bank_name": "ING",
                    "balance": 100000.0,
                    "is_depot": True,
                },
            ],
            "positions": [{"name": "ETF", "market_value": 100000.0}],
            "exemption_total": 1000.0,
            "exemption_used": 200.0,
            "stale": False,
        },
    )
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(
            async_entries=lambda dom: [ff_entry] if dom == "finance_hub" else []
        ),
        data={"finance_hub": {"ff_entry_1": coord}},
    )
    res = _collect_finanzfluss(hass)
    assert res["discovered"] is True
    assert res["cash"] == 5000.0
    assert res["depot_value"] == 100000.0


def test_backfill_overwrites_zero_snapshots_with_ff_periods() -> None:
    """Backfill replaces poisoned 0.0 snapshots and interpolates daily points."""
    history_store = SimpleNamespace(
        data={
            "snapshots": {
                "2026-01-01": {"date": "2026-01-01", "net_worth": 0.0},
                "2026-02-01": {"date": "2026-02-01", "net_worth": 0.0},
            }
        }
    )
    ff_coord = SimpleNamespace(
        connection_type="native_finanzfluss",
        data={
            "cashflow_periods": [
                {"month": "2026-01", "income": 4000.0, "expenses": 2000.0},
                {"month": "2026-02", "income": 4500.0, "expenses": 2500.0},
            ]
        },
    )
    hass = SimpleNamespace(data={"finance_hub": {"ff_1": ff_coord}})
    backfill_historical_snapshots(
        hass,
        history_store,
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
    snaps = history_store.data["snapshots"]
    assert snaps["2026-01-01"]["net_worth"] > 0.0
    assert snaps["2026-02-01"]["net_worth"] > 0.0
    assert "2026-01-15" in snaps
    assert snaps["2026-01-15"]["net_worth"] > 0.0


def test_repair_corrupted_snapshots_multi_day_outage_and_trailing_boot_dip() -> None:
    """Multi-day outages (>=3 days) are flagged incomplete without Yahoo (never linearly fabricated); trailing boot dip is repaired."""
    snaps: dict = {
        "2026-12-01": {
            "date": "2026-12-01",
            "net_worth": 465000.0,
            "total_depot": 450000.0,
            "total_cash": 15000.0,
        },
    }
    for d in range(2, 12):
        ds = f"2026-12-{d:02d}"
        snaps[ds] = {
            "date": ds,
            "net_worth": 1.0,
            "total_depot": 0.0,
            "total_cash": 1.0,
        }
    snaps["2026-12-12"] = {
        "date": "2026-12-12",
        "net_worth": 468000.0,
        "total_depot": 453000.0,
        "total_cash": 15000.0,
    }
    snaps["2026-12-13"] = {
        "date": "2026-12-13",
        "net_worth": 10.0,
        "total_depot": 0.0,
        "total_cash": 10.0,
    }

    repaired = repair_corrupted_snapshots(snaps)
    assert repaired == 11
    assert snaps["2026-12-06"]["interpolated"] is False
    assert snaps["2026-12-06"]["incomplete"] is True
    assert snaps["2026-12-06"]["outlier_reason"] == "dip"
    assert snaps["2026-12-13"]["net_worth"] > 460000.0
    assert snaps["2026-12-13"]["interpolated"] is True


def test_boot_race_guard_blocks_zero_depot_snapshot_even_without_degraded_list() -> (
    None
):
    """should_record_snapshot rejects a 10 EUR / 0 depot snapshot even if degraded_providers is empty."""
    mgr = ProviderCacheManager({})
    snaps = {
        "2026-12-20": {
            "date": "2026-12-20",
            "net_worth": 469494.91,
            "total_depot": 455410.84,
            "total_cash": 14084.07,
        }
    }
    assert (
        mgr.should_record_snapshot(
            snaps, 10.0, candidate_cash=10.0, candidate_depot=0.0
        )
        is False
    )
    assert (
        mgr.should_record_snapshot(
            snaps, 468000.0, candidate_cash=14000.0, candidate_depot=454000.0
        )
        is True
    )
