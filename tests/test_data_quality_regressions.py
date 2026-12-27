"""Regression tests for snapshot quality, reconciliation, ETC classification, FX, and HTML unescaping."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.finance_hub.const import (
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_FINTS,
    DOMAIN,
)
from custom_components.finance_hub.discovery_brokers import (
    _collect_traderepublic,
    _collect_trading212,
)
from custom_components.finance_hub.history_backfill import (
    backfill_historical_snapshots,
)
from custom_components.finance_hub.history_store import FinTSHistoryStore
from custom_components.finance_hub.history_yahoo import (
    _apply_daily_pnl_and_price_from_cache,
    resolve_yahoo_query,
)
from custom_components.finance_hub.hub_coordinator import (
    HUB_COORDINATOR_KEY,
    FinTSPortfolioHubCoordinator,
)
from custom_components.finance_hub.hub_coordinator_helpers import (
    apply_display_name_map,
    apply_fx_to_foreign_positions,
    enrich_empty_psd2_transactions,
)
from custom_components.finance_hub.local_db import (
    _load_local_history_sync,
    _sync_local_history_sync,
)
from custom_components.finance_hub.mcp_core import McpServerCore
from custom_components.finance_hub.mcp_tools_portfolio import register_portfolio_tools
from custom_components.finance_hub.portfolio import compute_portfolio_analytics
from custom_components.finance_hub.portfolio_classify import classify_asset
from custom_components.finance_hub.portfolio_reconcile import (
    build_canonical_accounts_list,
    compute_broker_reconciliation,
)
from custom_components.finance_hub.provider_cache import ProviderCacheManager
from custom_components.finance_hub.providers.informer import parse_informer_html
from custom_components.finance_hub.snapshot_repair import (
    migrate_corrupted_snapshots,
    repair_corrupted_snapshots,
)
from custom_components.finance_hub.traderepublic_parsers import (
    build_tr_holding,
    parse_ticker_quote,
)


def test_get_bank_coordinators_excludes_broker_coordinators() -> None:
    hass = MagicMock()
    hass.data = {
        DOMAIN: {
            "fints_1": SimpleNamespace(connection_type=CONNECTION_TYPE_FINTS, client=object()),
            "psd2_1": SimpleNamespace(connection_type=CONNECTION_TYPE_ENABLE_BANKING, client=object()),
            "t212_1": SimpleNamespace(connection_type="native_trading212", client=object()),
            "mm_1": SimpleNamespace(connection_type="native_moneymanager", client=object()),
            "ff_1": SimpleNamespace(connection_type="native_finanzfluss", client=object()),
            "alp_1": SimpleNamespace(connection_type="native_alpaca", client=object()),
        }
    }
    hub = FinTSPortfolioHubCoordinator(hass)
    ids = [eid for eid, _ in hub._get_bank_coordinators()]
    assert ids == ["fints_1", "psd2_1"]


def test_snapshot_guard_rejects_partial_depot_when_degraded() -> None:
    mgr = ProviderCacheManager({})
    mgr.degraded_providers.append({"name": "BrokerX", "reason": "stale_lkg_cache", "cached_at": ""})
    snaps = {
        "2026-12-20": {
            "date": "2026-12-20",
            "net_worth": 100000.0,
            "total_depot": 90000.0,
            "total_cash": 10000.0,
        }
    }
    assert (
        mgr.should_record_snapshot(snaps, 80000.0, candidate_cash=10000.0, candidate_depot=70000.0)
        is False
    )
    assert (
        mgr.should_record_snapshot(snaps, 99000.0, candidate_cash=10000.0, candidate_depot=89000.0)
        is True
    )


def test_record_daily_snapshot_clears_backfill_and_outlier_flags() -> None:
    store = FinTSHistoryStore(MagicMock(), "test")
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    store.data["snapshots"][today] = {
        "date": today,
        "net_worth": 1000.0,
        "backfilled": True,
        "interpolated": True,
        "outlier_reason": "dip",
        "incomplete": True,
    }
    store.record_daily_snapshot(
        {
            "net_worth": 120000.0,
            "total_cash": 20000.0,
            "total_depot": 100000.0,
            "etfs_total": 60000.0,
            "stocks_total": 20000.0,
            "crypto_total": 5000.0,
            "etc_total": 15000.0,
        }
    )
    snap = store.data["snapshots"][today]
    assert snap["source"] == "live"
    assert snap["backfilled"] is False
    assert snap["interpolated"] is False
    assert "outlier_reason" not in snap
    assert "incomplete" not in snap
    assert snap["etc_total"] == 15000.0


def test_repair_reconstructs_multi_day_gap_from_yahoo_and_migration_is_idempotent() -> None:
    snaps = {
        "2026-12-01": {"date": "2026-12-01", "net_worth": 110000.0, "total_cash": 10000.0, "total_depot": 100000.0},
        "2026-12-02": {"date": "2026-12-02", "net_worth": 50000.0, "total_cash": 10000.0, "total_depot": 40000.0},
        "2026-12-03": {"date": "2026-12-03", "net_worth": 50000.0, "total_cash": 10000.0, "total_depot": 40000.0},
        "2026-12-04": {"date": "2026-12-04", "net_worth": 50000.0, "total_cash": 10000.0, "total_depot": 40000.0},
        "2026-12-05": {"date": "2026-12-05", "net_worth": 112000.0, "total_cash": 10000.0, "total_depot": 102000.0},
    }
    yahoo = {
        "2026-12-02": {"total_depot": 99500.0, "etfs_total": 50000.0, "stocks_total": 20000.0, "crypto_total": 5000.0, "etc_total": 24500.0},
        "2026-12-03": {"total_depot": 100500.0, "etfs_total": 50500.0, "stocks_total": 20000.0, "crypto_total": 5000.0, "etc_total": 25000.0},
        "2026-12-04": {"total_depot": 101000.0, "etfs_total": 51000.0, "stocks_total": 20000.0, "crypto_total": 5000.0, "etc_total": 25000.0},
    }
    assert repair_corrupted_snapshots(snaps, yahoo_by_date=yahoo) == 3
    assert snaps["2026-12-03"]["interpolated"] is False
    assert snaps["2026-12-03"]["backfilled"] is True
    assert snaps["2026-12-03"]["etc_total"] == 25000.0

    # Migration repairs legacy frozen backfilled snapshots & multi-day interpolated runs
    store_data: dict = {
        "snapshots": {
            "2026-12-01": {"date": "2026-12-01", "net_worth": 105000.0, "total_cash": 10000.0, "total_depot": 95000.0, "etfs_total": 60000.0, "stocks_total": 50000.0, "crypto_total": 5000.0, "backfilled": True},
            "2026-12-02": {"date": "2026-12-02", "net_worth": 106000.0, "total_cash": 10000.0, "total_depot": 96000.0, "interpolated": True, "outlier_reason": "dip"},
            "2026-12-03": {"date": "2026-12-03", "net_worth": 107000.0, "total_cash": 10000.0, "total_depot": 97000.0, "interpolated": True, "outlier_reason": "dip"},
            "2026-12-04": {"date": "2026-12-04", "net_worth": 108000.0, "total_cash": 10000.0, "total_depot": 98000.0, "interpolated": True, "outlier_reason": "dip"},
        },
        "quarantine_queue": {"snapshot:2026-12-03": {"status": "quarantined"}},
    }
    dirty = migrate_corrupted_snapshots(store_data, yahoo_by_date=yahoo)
    assert {"2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"} <= dirty
    assert store_data["snapshots"]["2026-12-01"]["etfs_total"] is None
    assert store_data["snapshots"]["2026-12-03"]["etc_total"] == 25000.0
    assert "snapshot:2026-12-03" not in store_data["quarantine_queue"]
    assert migrate_corrupted_snapshots(store_data, yahoo_by_date=yahoo) == set()


def test_backfill_uses_yahoo_classes_or_none_never_today_static() -> None:
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    store = SimpleNamespace(data={"snapshots": {}})
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    backfill_historical_snapshots(
        hass,
        store,
        all_txs=[{"date": "2026-12-20", "amount": 100.0}],
        own_ibans=set(),
        own_names=set(),
        portfolio={
            "total_net_worth": 100000.0,
            "total_cash": 10000.0,
            "total_depot": 90000.0,
            "etfs_total": 55555.0,
            "stocks_total": 22222.0,
            "crypto_total": 11111.0,
            "etc_total": 1112.0,
        },
        skip_today=True,
    )
    assert today not in store.data["snapshots"]
    assert store.data["snapshots"]["2026-12-20"]["etfs_total"] is None
    assert store.data["snapshots"]["2026-12-20"]["etc_total"] is None


def test_local_db_round_trips_net_worth_and_etc_nullable(tmp_path) -> None:
    db_file = str(tmp_path / "finance_hub.db")
    _sync_local_history_sync(
        db_path=db_file,
        portfolio={
            "total_net_worth": 150000.0,
            "total_cash": 10000.0,
            "total_depot": 140000.0,
            "etfs_total": 80000.0,
            "stocks_total": 30000.0,
            "crypto_total": 5000.0,
            "etc_total": 25000.0,
            "all_positions": [],
        },
        transactions=[],
        own_ibans=set(),
        manual_accounts={},
        category_rules=[],
        budgets={},
        repaired_snapshots={
            "2026-12-01": {
                "net_worth": 140000.0,
                "total_cash": 10000.0,
                "total_depot": 130000.0,
                "etfs_total": None,
                "stocks_total": None,
                "crypto_total": None,
                "etc_total": None,
                "source": "tx_backfill",
                "backfilled": True,
            }
        },
    )
    loaded = _load_local_history_sync(db_file)
    assert loaded["snapshots"]["2026-12-01"]["net_worth"] == 140000.0
    assert loaded["snapshots"]["2026-12-01"]["etfs_total"] is None
    assert loaded["snapshots"]["2026-12-01"]["etc_total"] is None
    assert loaded["snapshots"]["2026-12-01"]["backfilled"] is True
    con = sqlite3.connect(db_file)
    cols = {r[1] for r in con.execute("PRAGMA table_info(fints_snapshots)")}
    con.close()
    assert {"etc_total", "snapshot_source", "backfilled", "interpolated", "outlier_reason"} <= cols


def test_etc_classification_and_two_same_named_depots_disambiguated() -> None:
    assert classify_asset({"isin": "DE000EWG2LD7", "name": "BOERSE STUTTG. EUWAX-GOLD"}) == "etc"
    assert classify_asset({"isin": "DE000A2T0VU5", "name": "Xtrackers IE Physical Gold ETC"}) == "etc"

    portfolio = compute_portfolio_analytics(
        fints_accounts={
            "a1": {"bank_name": "ING", "name": "Girokonto", "iban": "DE00000000000000000001", "balance": 1000.0},
        },
        fints_holdings_accounts={
            "d1": {
                "bank_name": "ING",
                "product_name": "Direkt-Depot",
                "iban": "DE00000000000000000752",
                "total_value": 100000.0,
                "holdings": [
                    {"isin": "DE000EWG2LD7", "name": "EUWAX Gold II", "pieces": 100, "market_value": 100.0, "total_value": 10000.0},
                    {"isin": "IE00BYZK4552", "name": "iShares Automation &amp; Robotics UCITS ETF", "pieces": 100, "market_value": 900.0, "total_value": 90000.0},
                ],
            },
            "d2": {
                "bank_name": "ING",
                "product_name": "Direkt-Depot",
                "iban": "DE00000000000000000792",
                "total_value": 12000.0,
                "holdings": [
                    {"isin": "US0846707026", "name": "Berkshire Hathaway B", "pieces": 20, "market_value": 600.0, "total_value": 12000.0},
                ],
            },
        },
        external_data={"brokers": {}, "accounts": [], "positions": []},
        manual_accounts={},
    )
    assert portfolio["etc_total"] == 10000.0
    assert portfolio["etfs_total"] == 90000.0
    assert portfolio["stocks_total"] == 12000.0
    assert all("&amp;" not in p["name"] for p in portfolio["all_positions"])

    accts = build_canonical_accounts_list(portfolio)
    assert len(accts) == 3  # 1 cash + 2 distinct ING depots, ZERO duplicates
    depot_names = sorted(a["name"] for a in accts if a.get("kind") == "depot")
    assert depot_names == ["Direkt-Depot (•••0752)", "Direkt-Depot (•••0792)"]

    warns = compute_broker_reconciliation(portfolio["depots_list"], portfolio["all_positions"], {"d1": {"bank_name": "ING", "product_name": "Direkt-Depot", "total_value": 50000.0, "holdings": []}})
    assert any(w["reason"] == "missing_holdings" for w in warns)


def test_tr_holding_recovery_t212_fx_and_yahoo_daily_pnl() -> None:
    px, prev_c = parse_ticker_quote({"last": {"price": 80000.0}, "pre": {"price": 78000.0}})
    assert (px, prev_c) == (80000.0, 78000.0)
    h = build_tr_holding(
        {"instrumentType": "crypto"},
        isin="XF000BTC0017",
        name="Bitcoin",
        net_size=0.1,
        average_buy_in=70000.0,
        pos_value=8000.0,
        pos_invested=7000.0,
        prices={"XF000BTC0017": 80000.0},
        prev_closes={"XF000BTC0017": 78000.0},
    )
    assert h["quantity"] == 0.1
    assert h["profit_loss"] == 1000.0
    assert h["daily_pnl"] == 200.0

    assert resolve_yahoo_query({"isin": "XF000BTC0017", "name": "Bitcoin"}) == "BTC-EUR"
    assert resolve_yahoo_query({"ticker": "CVX_US_EQ", "name": "CVX_US_EQ"}) == "CVX"

    # Legacy single-position TR recovery
    tr_entry = SimpleNamespace(entry_id="tr1", title="Trade Republic", data={"connection_type": "native_traderepublic"}, options={}, disabled_by=None, runtime_data=SimpleNamespace(data={"available_cash": 1000.0, "invested_capital": 5000.0, "holdings": [{"isin": "XF000BTC0017", "name": "Bitcoin", "value": 6000.0}]}))
    hass_tr = MagicMock()
    hass_tr.config_entries.async_entries.side_effect = lambda d: [tr_entry] if d == DOMAIN else []
    hass_tr.data = {}
    tr_res = _collect_traderepublic(hass_tr)
    assert tr_res["positions"][0]["invested"] == 5000.0
    assert tr_res["positions"][0]["profit_loss"] == 1000.0

    # Trading 212 single-position EUR consistency
    t212_entry = SimpleNamespace(entry_id="t1", title="Trading 212", data={"connection_type": "native_trading212"}, options={}, disabled_by=None, runtime_data=SimpleNamespace(data={"currency": "EUR", "free_cash": 50.0, "invested": 3.23, "ppl": -0.04, "total_value": 53.19, "positions": [{"ticker": "CVX_US_EQ", "quantity": 0.0163, "averagePrice": 218.40, "currentPrice": 209.73, "ppl": -0.04}]}))
    hass_t212 = MagicMock()
    hass_t212.config_entries.async_entries.side_effect = lambda d: [t212_entry] if d == DOMAIN else []
    hass_t212.data = {}
    t212_res = _collect_trading212(hass_t212)
    cvx = t212_res["positions"][0]
    assert round(cvx["market_value"] - cvx["invested"], 2) == cvx["profit_loss"] == -0.04

    # Multi-position foreign FX helper
    p_fx = {"all_positions": [{"native_currency": "USD", "quantity": 1.0, "native_current_price": 108.0, "market_value": 108.0, "invested": 100.0, "profit_loss": 2.0}]}
    apply_fx_to_foreign_positions(p_fx, {"USD": 1.08})
    assert p_fx["all_positions"][0]["market_value"] == 100.0
    assert p_fx["all_positions"][0]["invested"] == 98.0

    # Yahoo daily PnL & missing crypto qty/price backfill
    pos_list = [{"isin": "XF000BTC0017", "name": "Bitcoin", "market_value": 8000.0, "quantity": 0.0, "current_price": 0.0, "daily_pnl": 0.0, "daily_pnl_percent": 0.0}]
    _apply_daily_pnl_and_price_from_cache(pos_list, {"XF000BTC0017": {"data": {"currency": "EUR", "daily_closes": {"2026-12-24": 78000.0, "2026-12-25": 80000.0}}}}, {"EUR": 1.0})
    assert pos_list[0]["current_price"] == 80000.0
    assert pos_list[0]["quantity"] == 0.1
    assert pos_list[0]["daily_pnl"] == 200.0
    assert pos_list[0]["daily_pnl_percent"] == 2.56

    # Holiday/weekend flat carry-forward closes are skipped when computing daily_pnl
    etf_list = [{"isin": "IE000OEF25S1", "name": "Test ETF", "market_value": 6260.0, "quantity": 1000.0, "current_price": 6.26, "daily_pnl": 0.0, "daily_pnl_percent": 0.0}]
    _apply_daily_pnl_and_price_from_cache(
        etf_list,
        {"IE000OEF25S1": {"data": {"currency": "EUR", "daily_closes": {"2026-12-23": 6.29, "2026-12-24": 6.26, "2026-12-25": 6.26}}}},
        {"EUR": 1.0},
    )
    assert etf_list[0]["daily_pnl"] == -30.0
    assert etf_list[0]["daily_pnl_percent"] == -0.48


def test_html_unescape_and_psd2_tx_enrichment() -> None:
    parsed = parse_informer_html("<title>AI &amp; Quantum ETF | IE0000ZL1RD2</title>", "https://www.finanzfluss.de/informer/etf/ie0000zl1rd2/")
    assert parsed is not None and "&amp;" not in parsed["name"] and "&" in parsed["name"]

    p_names = {"all_positions": [{"isin": "IE00BYZK4552", "name": "Old &amp; Raw"}]}
    apply_display_name_map(p_names, {"IE00BYZK4552": "iShares Automation &amp; Robotics"})
    assert p_names["all_positions"][0]["name"] == "iShares Automation & Robotics"

    txs = [
        {"id": "abc123", "tx_id": "", "date": "2026-12-22", "amount": 347.38, "currency": "EUR", "purpose": "", "applicant_name": ""},
        {"id": "def456", "tx_id": "", "date": "2026-12-10", "amount": -25.0, "currency": "EUR", "purpose": "", "applicant_name": ""},
    ]
    enrich_empty_psd2_transactions(
        txs,
        {"tr": SimpleNamespace(data={"recent_transactions": [{"title": "Dividend Corp", "subtitle": "Cash Dividend", "amount": 347.38, "timestamp": "2026-12-22T10:00:00Z"}]})},
    )
    assert txs[0]["tx_id"] == "abc123"
    assert txs[0]["applicant_name"] == "Dividend Corp"
    assert txs[0]["purpose"] == "Cash Dividend"
    assert txs[1]["tx_id"] == "def456"
    assert txs[1]["metadata_incomplete"] is True
    assert "Debit" in txs[1]["description"]


@pytest.mark.asyncio
async def test_mcp_net_worth_history_data_quality() -> None:
    store = FinTSHistoryStore(MagicMock(), "test")
    store.data["snapshots"] = {
        "2026-12-25": {"date": "2026-12-25", "net_worth": 100000.0, "total_depot": 90000.0, "backfilled": True},
        "2026-12-26": {"date": "2026-12-26", "net_worth": 101000.0, "total_depot": 91000.0, "interpolated": True, "outlier_reason": "dip"},
        "2026-12-27": {"date": "2026-12-27", "net_worth": 102000.0, "total_depot": 92000.0, "backfilled": False, "interpolated": False},
    }
    hub = SimpleNamespace(data={"portfolio": {}}, history_store=store)
    hass = MagicMock()
    hass.data = {DOMAIN: {HUB_COORDINATOR_KEY: hub}}
    core = McpServerCore("finance_hub", "2.2.2")
    register_portfolio_tools(core, hass)
    res = await core.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "finance_get_net_worth_history", "arguments": {"days": 7}}})
    payload = json.loads(res["result"]["content"][0]["text"])  # type: ignore[index]
    dq = payload["data_quality"]
    assert dq["live_days"] == 1
    assert dq["backfilled_days"] == 1
    assert dq["interpolated_days"] == 1
    assert dq["reliable"] is False
    assert dq["warnings"]
    assert payload["depot_delta_eur"] == 2000.0
