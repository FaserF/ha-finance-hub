"""Tests for smart_insights analytics and PWA manifest view."""

from __future__ import annotations

import json

import pytest

from custom_components.finance_hub.frontend import FinanceHubManifestView
from custom_components.finance_hub.plus_features import compute_plus_analytics


def test_smart_insights_calculations() -> None:
    """Verify Emergency Fund Runway, HHI, 4% SWR / FIRE, MTD Spend Pace, and Tax Shield."""
    res = compute_plus_analytics(
        portfolio={
            "total_cash": 12000.0,
            "total_depot": 88000.0,
            "total_net_worth": 100000.0,
            "expected_annual_interest": 300.0,
            "exemption_order_limit": 1000.0,
            "exemption_order_used": 600.0,
            "all_positions": [
                {"name": "ETF A", "market_value": 50000.0},
                {"name": "Stock B", "market_value": 30000.0},
                {"name": "Crypto C", "market_value": 8000.0},
            ],
        },
        analytics={
            "monthly_income": 4000.0,
            "monthly_expenses": 2000.0,
            "current_month_income": 4000.0,
            "current_month_expenses": 1000.0,
        },
        xray={"performance": {"twror_pct": 8.0}},
        transactions=[],
        manual_accounts={},
        goals=[],
        snapshots=[],
    )
    si = res["smart_insights"]
    assert si["emergency_runway_months"] == 6.0
    assert si["runway_status"] == "strong"
    assert si["runway_target_gap"] == 0.0
    assert si["effective_holdings"] > 2.0
    assert si["top_1_pct"] == pytest.approx(56.8, abs=0.1)
    assert si["concentration_warning"] is True
    assert si["swr_4pct_monthly"] == pytest.approx(333.33, abs=0.01)
    assert si["fire_target"] == 600000.0
    assert si["years_to_fi"] is not None and si["years_to_fi"] > 0
    assert si["exemption_remaining"] == 400.0
    assert si["exemption_utilization_pct"] == 60.0
    assert si["estimated_tax_saved"] == pytest.approx(158.25, abs=0.01)


@pytest.mark.asyncio
async def test_pwa_manifest_view_targets_finance_hub() -> None:
    """FinanceHubManifestView serves a standalone manifest scoped to /finance-hub."""
    view = FinanceHubManifestView()
    assert view.requires_auth is False
    resp = await view.get(None)  # type: ignore[arg-type]
    assert resp.status == 200
    body = json.loads(resp.text)
    assert body["start_url"] == "/finance-hub?standalone=1"
    assert body["scope"] == "/finance-hub"
    assert body["display"] == "standalone"


def test_finanzguru_forecast_safe_to_spend_and_category_stats() -> None:
    """Forecast Safe-to-Spend stays realistic pre-payday, and category_stats aggregates full history."""
    from custom_components.finance_hub.analytics import compute_cashflow_analytics

    txs = [
        {
            "id": "1",
            "date": "2026-10-28",
            "amount": 4000.0,
            "applicant_name": "Employer",
            "purpose": "Gehalt",
        },
        {
            "id": "2",
            "date": "2026-11-28",
            "amount": 4000.0,
            "applicant_name": "Employer",
            "purpose": "Gehalt",
        },
        {
            "id": "3",
            "date": "2026-10-05",
            "amount": -1000.0,
            "applicant_name": "Landlord",
            "purpose": "Miete",
        },
        {
            "id": "4",
            "date": "2026-11-05",
            "amount": -1000.0,
            "applicant_name": "Landlord",
            "purpose": "Miete",
        },
        {
            "id": "5",
            "date": "2026-12-02",
            "amount": -1000.0,
            "applicant_name": "Landlord",
            "purpose": "Miete",
        },
    ]
    analytics = compute_cashflow_analytics(txs, own_ibans=set())
    assert analytics["savings_rate_30d"] == analytics["monthly_savings_rate"]
    assert (
        analytics["category_stats"]["by_year"]["2026"]["expense"]["Housing"] == 3000.0
    )
    assert analytics["category_stats"]["by_year"]["2026"]["income"]["Salary"] == 8000.0

    plus = compute_plus_analytics(
        portfolio={
            "total_cash": 10000.0,
            "total_depot": 50000.0,
            "total_net_worth": 60000.0,
        },
        analytics={
            **analytics,
            "current_month_income": 50.0,
            "current_month_expenses": 1000.0,
        },
        xray={},
        transactions=txs,
        manual_accounts={},
        goals=[],
        snapshots=[],
    )
    avail = plus["available_income"]
    assert avail["expected_income"] == 4000.0
    assert avail["available_to_month_end"] > 0
    assert len(plus["personal_briefing"]) >= 1
