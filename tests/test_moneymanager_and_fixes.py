"""Tests for MoneyManager migration/dedup and portfolio/analytics/xray fixes."""

from __future__ import annotations

from custom_components.finance_hub.analytics import (
    categorize_transaction,
    enrich_transactions,
    extract_counterparty_fallback,
)
from custom_components.finance_hub.dedup import deduplicate_transactions
from custom_components.finance_hub.portfolio import compute_portfolio_analytics
from custom_components.finance_hub.providers.moneymanager import (
    extract_moneymanager_accounts,
    extract_moneymanager_transactions,
)
from custom_components.finance_hub.xray import FinTSXRayEngine


def test_dual_ing_extra_konten_not_merged_and_have_interest() -> None:
    """Two ING Extra-Konten with distinct IBANs must stay separate with non-zero rate."""
    fints_accounts = {
        "DE62500105175806408409": {
            "iban": "DE62500105175806408409",
            "display_name": "ING Extra-Konto ETFs",
            "bank_name": "ING Deutschland",
            "balance": 5000.0,
            "connection_type": "fints",
        },
        "DE89500105175806422376": {
            "iban": "DE89500105175806422376",
            "display_name": "ING Extra-Konto Aktien",
            "bank_name": "ING Deutschland",
            "balance": 3000.0,
            "connection_type": "fints",
        },
    }
    res = compute_portfolio_analytics(
        fints_accounts=fints_accounts,
        fints_holdings_accounts={},
        external_data={
            "brokers": {"revolut": {"cash": 200.0}},
            "accounts": [
                {
                    "type": "cash",
                    "name": "Revolut EUR",
                    "broker": "Revolut",
                    "balance": 200.0,
                }
            ],
            "positions": [],
        },
        manual_accounts={},
    )
    assert len(res["cash_accounts"]) == 3
    ing_accs = [c for c in res["cash_accounts"] if "Extra-Konto" in c["name"]]
    assert len(ing_accs) == 2
    assert all(c["interest_rate"] > 0 for c in ing_accs)
    assert res["by_broker"]["ING Deutschland"] == 8000.0
    assert res["by_broker"]["Revolut"] == 200.0


def test_moneymanager_transactions_dedup_against_fints() -> None:
    """MoneyManager transactions duplicate to FinTS within 2d/0.01 EUR are dropped."""
    mm_data = {
        "dashboard_data": {
            "assetRatio": [
                {"assetName": "Bargeld", "assetMoney": "150.00"},
                {"assetName": "ING Girokonto", "assetMoney": "1000.00"},
            ]
        },
        "transactions": [
            {
                "id": "1",
                "mbDate": "2026-12-02",
                "mbCash": "81.59",
                "inOutType": "Expense",
                "inOutCode": "1",
                "mbCategory": "Groceries",
                "mbContent": "Aldi",
                "payType": "ING Girokonto",
            },
            {
                "id": "2",
                "mbDate": "2026-12-05",
                "mbCash": "12.50",
                "inOutType": "Expense",
                "inOutCode": "1",
                "mbCategory": "Dining",
                "mbContent": "Bakery",
                "payType": "Bargeld",
            },
        ],
    }
    accs = extract_moneymanager_accounts(mm_data)
    assert len(accs) == 2

    mm_txs = extract_moneymanager_transactions(mm_data)
    fints_txs = [
        {
            "id": "fints_1",
            "date": "2026-12-02",
            "amount": -81.59,
            "applicant_name": "VISA ALDI SUED",
            "purpose": "Einkauf",
            "source": "fints",
        }
    ]
    merged = deduplicate_transactions(fints_txs + mm_txs)
    assert len(merged) == 2
    assert {t["id"] for t in merged} == {"fints_1", "mm_2"}


def test_transaction_enrichment_and_counterparty_fallback() -> None:
    """WP.ABRECHNUNG is internal, Zins/Dividende is Investments, empty applicant gets fallback."""
    txs = [
        {
            "id": "1",
            "date": "2026-12-10",
            "amount": -500.0,
            "applicant_name": "",
            "purpose": "WP.ABRECHNUNG 0506590741001Kauf ISINIE00BG0J4C88ISHSIV",
        },
        {
            "id": "2",
            "date": "2026-12-11",
            "amount": 25.4,
            "applicant_name": "",
            "purpose": "Zins/DividendeISIN JP3122400009 ADVANTEST",
        },
    ]
    enriched = enrich_transactions(txs, own_ibans=set())
    assert enriched[0]["is_internal"] is True
    assert enriched[0]["applicant_name"] == "Wertpapierabrechnung"
    assert enriched[1]["is_internal"] is False
    assert enriched[1]["category"] == "Investments"
    assert enriched[1]["applicant_name"] == "ADVANTEST"
    assert categorize_transaction(txs[1]) == "Investments"
    assert extract_counterparty_fallback(txs[1]) == "ADVANTEST"


def test_xray_performance_risk_reads_market_value() -> None:
    """_compute_performance_risk should use market_value/profit_loss from portfolio.py."""
    engine = FinTSXRayEngine.__new__(FinTSXRayEngine)
    perf = engine._compute_performance_risk(
        positions=[{"market_value": 11000.0, "profit_loss": 1000.0}],
        snapshots=[
            {"date": "2026-12-11", "total_depot": 10000.0},
            {"date": "2026-12-12", "total_depot": 10500.0},
            {"date": "2026-12-13", "total_depot": 10200.0},
            {"date": "2026-12-14", "total_depot": 11000.0},
        ],
        ecb_deposit_rate=2.0,
    )
    assert perf["ttwror_pct"] == 10.0
    assert perf["izf_pct"] == 10.0
    assert perf["volatility_1y_pct"] > 0
    assert perf["max_drawdown_pct"] > 0


def test_yield_and_tax_summary_and_depots_konten_split() -> None:
    """compute_yield_and_tax_summary aggregates dividends, interest, and taxes."""
    from custom_components.finance_hub.analytics import compute_yield_and_tax_summary

    txs = [
        {
            "date": "2026-12-10",
            "amount": 120.5,
            "applicant_name": "",
            "purpose": "Zins/DividendeISIN JP3122400009 ADVANTEST",
        },
        {
            "date": "2026-12-11",
            "amount": 15.0,
            "applicant_name": "Trade Republic",
            "purpose": "Zinsgutschrift Dezember",
        },
        {
            "date": "2026-12-12",
            "amount": -30.25,
            "applicant_name": "ING",
            "purpose": "Kapitalertragsteuer",
        },
    ]
    res = compute_yield_and_tax_summary(txs)
    assert res["dividends_eur"] == 120.5
    assert res["interest_eur"] == 15.0
    assert res["taxes_fees_eur"] == -30.25


def test_parse_informer_html_extracts_nuxt_etf_details() -> None:
    """parse_informer_html extracts title, ISIN, WKN, TER, and replication from Nuxt SSR."""
    from custom_components.finance_hub.providers.informer import parse_informer_html

    html = """
    <html><head>
    <title>Xtrackers AI &amp; Big Data UCITS ETF | IE00BGV5VN51 | A2N6LC</title>
    </head><body>
    <script id="__NUXT_DATA__" type="application/json">
    [{"isin":1,"name":2,"totalExpenseRatio":3,"replicationMethod":4,"isDistributing":5,"fundVolume":6},
    "IE00BGV5VN51","Xtrackers Artificial Intelligence and Big Data UCITS ETF 1C",0.35,"physical",false,5000000000]
    </script></body></html>
    """
    res = parse_informer_html(
        html, "https://www.finanzfluss.de/informer/etf/ie00bgv5vn51/"
    )
    assert res is not None
    assert res["isin"] == "IE00BGV5VN51"
    assert res["wkn"] == "A2N6LC"
    assert res["ter"] == 0.35
    assert res["replication"] == "physical"
    assert res["distribution"] == "Thesaurierend"
    assert res["asset_type"] == "etf"


def test_plus_features_benchmark_goals_calendar_and_real_estate() -> None:
    """compute_plus_analytics computes benchmarks, available income, calendar, goals, and real estate."""
    from custom_components.finance_hub.plus_features import compute_plus_analytics

    res = compute_plus_analytics(
        portfolio={
            "total_net_worth": 450000.0,
            "total_depot": 400000.0,
            "expected_annual_interest": 240.0,
        },
        analytics={"current_month_income": 4000.0, "current_month_expenses": 1500.0},
        xray={"performance": {"twror_pct": 10.0}},
        transactions=[
            {
                "date": "2026-12-10",
                "amount": 200.0,
                "applicant_name": "",
                "purpose": "Zins/DividendeISIN JP3122400009 ADVANTEST",
            }
        ],
        manual_accounts={
            "flat1": {
                "id": "flat1",
                "name": "Wohnung",
                "type": "real_estate",
                "balance": 350000.0,
                "purchase_price": 300000.0,
                "mortgage": 200000.0,
            }
        },
        goals=[{"id": "g1", "name": "500k", "target_amount": 500000.0}],
        snapshots=[
            {"date": "2026-01-01", "total_depot": 360000.0},
            {"date": "2026-12-14", "total_depot": 400000.0},
        ],
    )
    assert res["available_income"]["available_to_month_end"] == 2500.0
    assert len(res["benchmarks"]) == 4
    assert res["dividend_interest_calendar"]["received_dividends_total"] == 200.0
    assert res["real_estate"][0]["equity"] == 150000.0
    assert res["real_estate"][0]["pnl"] == 50000.0
    assert res["goals"][0]["progress_pct"] == 90.0


def test_portfolio_breakdown_cumulates_direct_and_etf_holdings() -> None:
    """compute_portfolio_breakdown cumulates direct stock with ETF constituent weight."""
    from custom_components.finance_hub.plus_features import compute_portfolio_breakdown

    positions = [
        {
            "isin": "US0378331005",
            "name": "Apple Inc.",
            "asset_class": "stock",
            "market_value": 1000.0,
            "broker": "ING",
        },
        {
            "isin": "IE00B4L5Y983",
            "name": "iShares Core MSCI World",
            "asset_class": "etf",
            "market_value": 10000.0,
            "broker": "ING",
        },
    ]
    xray_cache = {
        "IE00B4L5Y983": {
            "data": {
                "top_holdings": [
                    {"name": "Apple", "weight_pct": 5.0},
                    {"name": "Microsoft", "weight_pct": 4.0},
                ]
            }
        }
    }
    rows = compute_portfolio_breakdown(positions, xray_cache)
    apple = next(r for r in rows if "apple" in r["name"].lower())
    assert apple["direct_value"] == 1000.0
    assert apple["indirect_value"] == 500.0
    assert apple["total_value"] == 1500.0
