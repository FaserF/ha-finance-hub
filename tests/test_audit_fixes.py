"""Regression tests for calculation, dedup, fallback, analytics, and X-Ray audit fixes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.finance_hub.analytics import (
    compute_auto_budgets,
    compute_cashflow_analytics,
    compute_category_stats_summary,
)
from custom_components.finance_hub.analytics_rules import _find_matched_transfer_ids
from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_TR_INTEREST_RATE,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from custom_components.finance_hub.dedup import (
    deduplicate_cash_accounts,
    deduplicate_transactions,
)
from custom_components.finance_hub.discovery_brokers import (
    _collect_traderepublic,
    _collect_trading212,
)
from custom_components.finance_hub.mcp_core import McpServerCore
from custom_components.finance_hub.mcp_tools_portfolio import register_portfolio_tools
from custom_components.finance_hub.paperless_sync import extract_invoice_metadata
from custom_components.finance_hub.plus_features import compute_plus_analytics
from custom_components.finance_hub.portfolio import compute_portfolio_analytics
from custom_components.finance_hub.portfolio_classify import classify_cash_account_type
from custom_components.finance_hub.provider_cache import ProviderCacheManager
from custom_components.finance_hub.traderepublic_api import TradeRepublicAPIClient
from custom_components.finance_hub.traderepublic_coordinator import (
    TradeRepublicNativeCoordinator,
)
from custom_components.finance_hub.xray import (
    FinTSXRayEngine,
    _derive_currencies_from_countries,
)
from custom_components.finance_hub.xray_parsers import _heuristic_metadata


def test_no_iban_finanzfluss_accounts_preserved_and_classified() -> None:
    """Multiple no-IBAN Finanzfluss accounts must not collapse and stay outside girokonto."""
    assert classify_cash_account_type("Mietkautionskonto", "Finanzfluss") == "festgeld"
    assert classify_cash_account_type("Bargeld", "Finanzfluss") == "bargeld"
    assert classify_cash_account_type("Privates Darlehen", "Finanzfluss") == "receivable"
    assert classify_cash_account_type("Girokonto", "ING") == "girokonto"

    accs = [
        {"name": "Privates Darlehen", "broker": "Finanzfluss", "iban": "", "account_category": "receivable", "balance": 3000.0, "provider": "native_finanzfluss"},
        {"name": "Bargeld", "broker": "Finanzfluss", "iban": "", "account_category": "bargeld", "balance": 500.0, "provider": "native_finanzfluss"},
        {"name": "Mietkautionskonto", "broker": "Finanzfluss", "iban": "", "account_category": "festgeld", "balance": 1000.0, "provider": "native_finanzfluss"},
        {"name": "Auslage Wohnzimmer", "broker": "Finanzfluss", "iban": "", "account_category": "receivable", "balance": 676.0, "provider": "native_finanzfluss"},
    ]
    merged, _ = deduplicate_cash_accounts(accs)
    assert len(merged) == 4
    assert round(sum(a["balance"] for a in merged), 2) == 5176.0

    portfolio = compute_portfolio_analytics(
        fints_accounts={"g1": {"bank_name": "ING", "name": "Girokonto", "iban": "DE00000000000000000001", "balance": 1000.0}},
        fints_holdings_accounts={},
        external_data={
            "brokers": {"finanzfluss": {"cash": 5176.0, "depot_value": 0.0}},
            "accounts": [{**a, "type": "cash"} for a in merged],
            "positions": [], "total_cash": 5176.0, "total_depot": 0.0,
        },
        manual_accounts={},
    )
    assert portfolio["total_cash"] == 6176.0
    assert portfolio["girokonto_total"] == 1000.0
    assert portfolio["festgeld_total"] == 1000.0


def test_mm_live_window_split_salary_card_and_drop_unmatched() -> None:
    """MM splits, fuzzy salary, and card FX match bank txs; unmatched bank channels drop."""
    txs = [
        {"id": "f_rent", "date": "2026-12-02", "amount": -1000.0, "source": "fints", "account_id": "giro", "applicant_name": "Vermieter GmbH", "purpose": "Miete"},
        {"id": "mm_r1", "date": "2026-12-02", "amount": -980.0, "source": "moneymanager", "account_id": "mm:Giro", "mm_category": "Housing", "purpose": "Miete Grund"},
        {"id": "mm_r2", "date": "2026-12-02", "amount": -10.0, "source": "moneymanager", "account_id": "mm:Giro", "mm_category": "Housing", "purpose": "Stellplatz"},
        {"id": "mm_r3", "date": "2026-12-02", "amount": -10.0, "source": "moneymanager", "account_id": "mm:Giro", "mm_category": "Housing", "purpose": "Nebenkosten"},
        {"id": "f_sal", "date": "2026-12-15", "amount": 3767.27, "source": "fints", "account_id": "giro", "applicant_name": "Employer AG", "purpose": "Gehalt Dezember"},
        {"id": "mm_sal", "date": "2026-12-14", "amount": 3753.18, "source": "moneymanager", "account_id": "mm:Giro", "mm_category": "Salary", "purpose": "Gehalt"},
        {"id": "f_card", "date": "2026-12-10", "amount": -50.60, "source": "fints", "account_id": "giro", "applicant_name": "VISA ACME SHOP", "purpose": "Kartenumsatz"},
        {"id": "mm_card", "date": "2026-12-07", "amount": -50.00, "source": "moneymanager", "account_id": "mm:Kreditkarte", "purpose": "ACME SHOP"},
        {"id": "mm_giro_dup", "date": "2026-12-12", "amount": -25.00, "source": "moneymanager", "account_id": "mm:Giro", "purpose": "Unmatched Giro"},
        {"id": "mm_pp_dup", "date": "2026-12-12", "amount": -12.00, "source": "moneymanager", "account_id": "mm:PayPal", "purpose": "Unmatched PayPal"},
        {"id": "mm_cash", "date": "2026-12-12", "amount": -7.50, "source": "moneymanager", "account_id": "mm:Barzahlung", "purpose": "Bakery"},
        {"id": "mm_cc_keep", "date": "2026-12-12", "amount": -19.99, "source": "moneymanager", "account_id": "mm:Kreditkarte", "purpose": "Unmatched Card"},
    ]
    kept = deduplicate_transactions(txs)
    assert {t["id"] for t in kept} == {"f_rent", "f_sal", "f_card", "mm_cash", "mm_cc_keep"}
    assert next(t for t in kept if t["id"] == "f_rent")["dedup_reason"] == "mm_split_sum"


def test_transfer_pair_order_independent_and_skips_mm_and_pending() -> None:
    """Positive leg before negative leg must still pair; MM-to-MM and pending skip."""
    txs = [
        {"id": "pos_first", "account_id": "acc_b", "date": "2026-12-01", "amount": 1500.0, "source": "fints"},
        {"id": "neg_second", "account_id": "acc_a", "date": "2026-12-02", "amount": -1500.0, "source": "fints"},
        {"id": "mm_a", "account_id": "mm:Giro", "date": "2026-12-03", "amount": -200.0, "source": "moneymanager"},
        {"id": "mm_b", "account_id": "mm:Barzahlung", "date": "2026-12-03", "amount": 200.0, "source": "moneymanager"},
        {"id": "pend_1", "account_id": "paperless:pending", "date": "2026-12-04", "amount": -50.0, "source": "paperless_pending"},
        {"id": "bank_1", "account_id": "acc_a", "date": "2026-12-04", "amount": 50.0, "source": "fints"},
    ]
    assert _find_matched_transfer_ids(txs) == {"pos_first", "neg_second"}


def test_cashflow_excludes_paperless_pending_and_internal_and_old_subs() -> None:
    """paperless_pending and is_internal excluded; cancelled subs excluded from cost."""
    old_date = (datetime.now(UTC) - timedelta(days=200)).strftime("%Y-%m-%d")
    old_prev = (datetime.now(UTC) - timedelta(days=230)).strftime("%Y-%m-%d")
    cur_date = datetime.now(UTC).strftime("%Y-%m-%d")
    prev_date = (datetime.now(UTC) - timedelta(days=31)).strftime("%Y-%m-%d")
    txs = [
        {"id": "p1", "date": cur_date, "amount": -469.20, "source": "paperless_pending", "purpose": "Finanzamtsbescheinigung"},
        {"id": "int1", "date": cur_date, "amount": -300.0, "source": "fints", "is_internal": True, "purpose": "PayPal pass-through"},
        {"id": "inc1", "date": cur_date, "amount": 2000.0, "source": "fints", "purpose": "Gehalt"},
        {"id": "sub_old_1", "date": old_prev, "amount": -50.0, "applicant_name": "OldService", "source": "fints"},
        {"id": "sub_old_2", "date": old_date, "amount": -50.0, "applicant_name": "OldService", "source": "fints"},
        {"id": "sub_act_1", "date": prev_date, "amount": -10.0, "applicant_name": "ActiveStream", "source": "fints"},
        {"id": "sub_act_2", "date": cur_date, "amount": -10.0, "applicant_name": "ActiveStream", "source": "fints"},
    ]
    res = compute_cashflow_analytics(txs, own_ibans=set())
    assert res["expenses_30d"] == 10.0
    assert res["subscriptions_monthly_cost"] == 10.0
    assert all(t["id"] != "int1" for t in res["recent_transactions"])

    stats = compute_category_stats_summary(txs, own_ibans=set())
    assert stats["by_month"][cur_date[:7]]["expense"].get("Insurance", 0.0) == 0.0

    budgets = compute_auto_budgets(
        [
            {"id": "a", "account_id": "x", "date": "2026-10-01", "amount": -1000.0},
            {"id": "b", "account_id": "y", "date": "2026-10-01", "amount": 1000.0},
            {"id": "c", "account_id": "x", "date": "2026-09-01", "amount": -1000.0},
            {"id": "d", "account_id": "y", "date": "2026-09-01", "amount": 1000.0},
        ],
        own_ibans=set(),
    )
    assert "Other" not in budgets


def test_paperless_excludes_bescheinigung_and_ertraegnisaufstellung() -> None:
    """Non-transaction tax certificates and policy statements return None."""
    for title in ("Finanzamtsbescheinigung 2024", "Erträgnisaufstellung 2024", "Versicherungsschein 2024"):
        doc = {"id": 1, "title": title, "created": "2026-12-20", "content": "Betrag: 469,20 EUR"}
        assert extract_invoice_metadata(doc, "https://docs.example.com") is None


def test_tr_psd2_fallback_rate_provider_tags_and_lkg_keying() -> None:
    """TR PSD2 fallback writes available_cash/net_value; provider tags drive LKG grouping."""
    coord = TradeRepublicNativeCoordinator.__new__(TradeRepublicNativeCoordinator)
    coord.config_entry = SimpleNamespace(entry_id="tr_1", data={CONF_TR_INTEREST_RATE: "ecb"}, options={})
    assert coord._configured_interest_rate() is None
    coord.data = {"available_cash": 1000.0, "net_value": 8000.0, "holdings": [{"isin": "XF000BTC0017", "market_value": 7000.0}]}
    eb_entry = SimpleNamespace(entry_id="eb_1", title="Trade Republic PSD2")
    eb_coord = SimpleNamespace(data={"total_balance": 7500.0, "accounts": []})
    coord.hass = SimpleNamespace(data={DOMAIN: {"eb_1": eb_coord}}, config_entries=SimpleNamespace(async_entries=lambda _d: [eb_entry]))
    fb = coord._try_psd2_fallback()
    assert fb is not None
    assert fb["available_cash"] == 7500.0 and fb["total_depot"] == 7000.0 and fb["net_value"] == 14500.0

    tr_entry = SimpleNamespace(
        entry_id="tr_n", title="Trade Republic", disabled_by=None,
        data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE, CONF_TR_INTEREST_RATE: "ecb"}, options={},
        runtime_data=SimpleNamespace(data={"available_cash": 500.0, "interest_rate": 2.25, "holdings": [{"isin": "XF000BTC0017", "market_value": 1000.0}]}),
    )
    t212_entry = SimpleNamespace(
        entry_id="t212_n", title="Trading 212", disabled_by=None,
        data={CONF_CONNECTION_TYPE: "native_trading212"}, options={},
        runtime_data=SimpleNamespace(data={"free_cash": 50.0, "invested": 10.0, "positions": {"CVX_US_EQ": {"ticker": "CVX_US_EQ", "ppl": 1.0}}}),
    )
    hass = MagicMock()
    hass.data = {}
    hass.config_entries.async_entries.side_effect = lambda d: [tr_entry, t212_entry] if d == DOMAIN else []
    tr_res = _collect_traderepublic(hass)
    assert tr_res["positions"][0]["provider"] == "native_traderepublic"
    assert tr_res["accounts"][0]["interest_rate"] == "ecb"
    assert _collect_trading212(hass)["positions"][0]["provider"] == "native_trading212"

    store_data: dict = {}
    ProviderCacheManager(store_data).resolve_external_brokers({
        "brokers": {
            "trade_republic": {"cash": 500.0, "depot_value": 1000.0, "positions_count": 1},
            "finanzfluss": {"cash": 200.0, "depot_value": 0.0, "positions_count": 0},
        },
        "accounts": [
            {"broker": "Trade Republic", "provider": "native_traderepublic", "balance": 500.0},
            {"broker": "Trade Republic", "provider": "native_finanzfluss", "balance": 200.0},
        ],
        "positions": [],
    })
    assert len(store_data["provider_lkg_cache"]["external"]["trade_republic"]["accounts"]) == 1
    assert store_data["provider_lkg_cache"]["external"]["finanzfluss"]["accounts"][0]["balance"] == 200.0


@pytest.mark.asyncio
async def test_tr_api_rate_under_one_percent() -> None:
    """User override interest_rate <= 1.0 is treated as percentage, not decimal fraction."""
    client = TradeRepublicAPIClient("+491700000000", "1234", "tok")
    client.ws = MagicMock(
        send=AsyncMock(),
        recv=AsyncMock(side_effect=['1 A {"categories": []}', '2 A {"amount": 1000.0}', "3 E {}", "4 E {}", "5 E {}"]),
    )
    res = await client.fetch_portfolio_data(interest_rate=0.75)
    assert res["interest_rate"] == 0.75


@pytest.mark.asyncio
async def test_xray_cagr_sharpe_geo_benchmarks_t12m_dividends_and_mcp() -> None:
    """X-Ray Sharpe uses CAGR; stock geo infers US; T12M yield & compound benchmark; MCP key."""
    engine = FinTSXRayEngine.__new__(FinTSXRayEngine)
    snaps = [
        {"date": "2024-12-27", "total_depot": 10000.0},
        {"date": "2025-12-27", "total_depot": 11500.0},
        {"date": "2026-12-27", "total_depot": 13408.0},
    ]
    perf = engine._compute_performance_risk(
        positions=[{"market_value": 13408.0, "profit_loss": 500.0}], snapshots=snaps, ecb_deposit_rate=2.75
    )
    assert perf["sharpe_ratio"] == round((perf["cagr_pct"] - 2.75) / perf["volatility_pct"], 2)
    assert perf["timeframes"]["max"] == perf["ttwror_pct"]
    assert _derive_currencies_from_countries({"United States": 70.0, "Germany": 30.0}) == {"USD": 70.0, "EUR": 30.0}
    us_meta = _heuristic_metadata({"isin": "US0846707026", "asset_class": "stock"})
    assert us_meta["countries"] == {"United States": 100.0} and us_meta["regions"] == {"Amerika": 100.0}
    assert _heuristic_metadata({"ticker": "CVX_US_EQ", "asset_class": "stock"})["currencies"] == {"USD": 100.0}

    recent_dt = (datetime.now(UTC) - timedelta(days=30)).strftime("%Y-%m-%d")
    plus = compute_plus_analytics(
        portfolio={"total_net_worth": 100000.0, "total_depot": 100000.0},
        analytics={"current_month_income": 3000.0, "current_month_expenses": 1000.0},
        xray={"performance": {"ttwror_pct": 20.0}},
        transactions=[
            {"date": "2022-05-01", "amount": 5000.0, "purpose": "Zins/Dividende Old"},
            {"date": recent_dt, "amount": 1000.0, "purpose": "Zins/Dividende Recent"},
        ],
        manual_accounts={}, goals=[],
        snapshots=[{"date": "2024-01-01", "total_depot": 80000.0}, {"date": "2026-01-01", "total_depot": 100000.0}],
    )
    msci = next(b for b in plus["benchmarks"] if "MSCI World" in b["name"])
    assert msci["period_pct"] == round((((1.085) ** (731 / 365.0)) - 1.0) * 100.0, 2)
    assert plus["dividend_interest_calendar"]["received_dividends_12m"] == 1000.0
    assert plus["dividend_interest_calendar"]["received_dividends_total"] == 6000.0
    assert plus["dividend_interest_calendar"]["dividend_yield_pct"] == 1.0

    hass = MagicMock()
    hass.data = {DOMAIN: {"_hub_coordinator": SimpleNamespace(data={"plus": plus})}}
    core = McpServerCore("finance_hub", "1.0")
    register_portfolio_tools(core, hass)
    import json

    rpc = await core.handle_jsonrpc(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "finance_get_dividends", "arguments": {}}}
    )
    assert rpc is not None and rpc["result"]["isError"] is False
    res = json.loads(rpc["result"]["content"][0]["text"])
    assert res["hub_dividends"]["received_dividends_12m"] == 1000.0
