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
