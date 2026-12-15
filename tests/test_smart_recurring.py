"""Tests for category auto-learning, unified recurring detection, price hikes, and annual amortization."""

from __future__ import annotations

import pytest

from custom_components.finance_hub.analytics import (
    compute_cashflow_analytics,
    detect_subscriptions,
    enrich_transactions,
)


def test_history_category_auto_learning() -> None:
    """Uncategorized transactions inherit dominant category learned from same merchant."""
    txs = [
        {
            "id": "1",
            "date": "2026-10-01",
            "amount": -25.0,
            "applicant_name": "UniqueClimbClub",
            "purpose": "Beitrag",
            "mm_category": "Sports & Leisure",
        },
        {
            "id": "2",
            "date": "2026-11-01",
            "amount": -25.0,
            "applicant_name": "UniqueClimbClub",
            "purpose": "Lastschrift",
        },
    ]
    enriched = enrich_transactions(txs, own_ibans=set())
    assert enriched[1]["category"] == "Sports & Leisure"


def test_unified_recurring_price_hike_detection() -> None:
    """Stable subscription that jumps >15% stays unified and gets flagged as price_hike."""
    txs = [
        {
            "id": f"m{m}",
            "date": f"2026-{m:02d}-01",
            "amount": -12.99,
            "applicant_name": "StreamPlus",
            "purpose": "Abo",
        }
        for m in range(1, 7)
    ] + [
        {
            "id": "m7",
            "date": "2026-07-01",
            "amount": -17.99,
            "applicant_name": "StreamPlus (New Plan)",
            "purpose": "Abo",
        }
    ]
    subs = detect_subscriptions(txs, own_ibans=set())
    assert len(subs) == 1
    s = subs[0]
    assert s["occurrences"] == 7
    assert s["amount"] == 17.99
    assert s["price_alert"] == "price_hike"
    assert s["previous_amount"] == 12.99
    assert s["price_change_eur"] == 5.0
    assert s["price_change_pct"] == pytest.approx(38.5, abs=0.1)


def test_yearly_recurring_and_annual_amortization() -> None:
    """Yearly payments are detected and amortized 1/12 per month when amortize_annual_in_stats=True."""
    txs = [
        {
            "id": "y1",
            "date": "2025-03-01",
            "amount": -120.0,
            "applicant_name": "Verein XY",
            "purpose": "Jahresbeitrag",
        },
        {
            "id": "y2",
            "date": "2026-03-01",
            "amount": -120.0,
            "applicant_name": "Verein XY",
            "purpose": "Jahresbeitrag",
        },
        {
            "id": "o1",
            "date": "2026-01-15",
            "amount": -50.0,
            "applicant_name": "Shop",
            "purpose": "Einkauf",
        },
        {
            "id": "o2",
            "date": "2026-02-15",
            "amount": -50.0,
            "applicant_name": "Shop",
            "purpose": "Einkauf",
        },
    ]
    res_raw = compute_cashflow_analytics(
        txs, own_ibans=set(), amortize_annual_in_stats=False
    )
    by_m_raw = {m["month"]: m["expenses"] for m in res_raw["monthly_series"]}
    assert by_m_raw["2026-03"] == 120.0

    res_amo = compute_cashflow_analytics(
        txs, own_ibans=set(), amortize_annual_in_stats=True
    )
    by_m_amo = {m["month"]: m["expenses"] for m in res_amo["monthly_series"]}
    assert by_m_amo["2026-03"] == pytest.approx(10.0, abs=0.01)
    assert by_m_amo["2026-01"] == pytest.approx(60.0, abs=0.01)
    yearly_sub = next(s for s in res_amo["subscriptions"] if s["cadence"] == "yearly")
    assert yearly_sub["amortized_monthly"] is True
