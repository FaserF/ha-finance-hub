"""Tests for German banking-day payday detection and 90-day spend-pace forecast."""

from __future__ import annotations

from datetime import date

from custom_components.finance_hub.payday import (
    compute_payday_cycle_forecast,
    describe_payday_pattern,
    detect_payday_pattern,
    is_banking_day,
    predict_next_payday,
)
from custom_components.finance_hub.plus_features import compute_plus_analytics


def test_german_bank_holidays() -> None:
    assert not is_banking_day(date(2026, 1, 1))
    assert not is_banking_day(date(2026, 4, 3))  # Good Friday 2026
    assert not is_banking_day(date(2026, 4, 6))  # Easter Monday 2026
    assert not is_banking_day(date(2026, 10, 3))
    assert not is_banking_day(date(2026, 12, 24))
    assert not is_banking_day(date(2026, 12, 31))
    assert is_banking_day(date(2026, 12, 29))  # Tuesday


def test_detect_last_banking_day_pattern_and_predict() -> None:
    # Last banking day of Jan, Feb, Mar, Apr 2026
    dates = [
        date(2026, 1, 30),  # Fri
        date(2026, 2, 27),  # Fri
        date(2026, 3, 31),  # Tue
        date(2026, 4, 30),  # Thu
    ]
    pattern = detect_payday_pattern(dates)
    assert pattern == ("last", 0)
    assert predict_next_payday(dates) == date(2026, 5, 29)  # May 31 is Sun
    assert "letzten Bankarbeitstag" in (describe_payday_pattern(pattern, "de") or "")
    assert "last banking day" in (describe_payday_pattern(pattern, "en") or "")


def test_payday_cycle_forecast_and_pace() -> None:
    txs = [
        {"id": "s1", "date": "2026-10-30", "amount": 3000.0, "applicant_name": "ACME Gehalt", "category": "Salary"},
        {"id": "s2", "date": "2026-11-30", "amount": 3000.0, "applicant_name": "ACME Gehalt", "category": "Salary"},
        {"id": "r1", "date": "2026-12-02", "amount": -1000.0, "applicant_name": "Vermieter", "category": "Housing"},
        {"id": "d1", "date": "2026-12-05", "amount": -450.0, "applicant_name": "Supermarkt", "category": "Groceries"},
        {"id": "sv", "date": "2026-12-03", "amount": -500.0, "applicant_name": "ETF Sparplan", "category": "Investments"},
        {"id": "rb", "date": "2026-12-06", "amount": 50.0, "applicant_name": "Kumpel", "category": "Dining"},
    ]
    subs = [{"merchant_key": "vermieter", "amount": 1000.0, "cadence": "monthly", "is_active": True, "already_charged_this_month": True, "typical_day": 2}]
    res = compute_payday_cycle_forecast(
        txs,
        subs,
        today=date(2026, 12, 10),
        reimbursements={"rb": {"category": "Dining"}},
    )
    assert res["last_payday"] == "2026-11-30"
    assert res["next_payday"] == "2026-12-30"
    assert res["days_until_payday"] == 20
    assert res["income"] == 3000.0
    assert res["contracts_paid"] == 1000.0
    assert res["savings"] == 500.0
    # 450 grocery minus 50 reimbursement = 400
    assert res["other_spending"] == 400.0
    assert res["free_to_spend"] == 1100.0
    assert res["daily_pace_90d"] > 0


def test_plus_analytics_opt_in_payday_cycle() -> None:
    txs = [
        {"id": "s1", "date": "2026-11-30", "amount": 2500.0, "applicant_name": "Gehalt AG", "category": "Salary"},
        {"id": "s2", "date": "2026-10-30", "amount": 2500.0, "applicant_name": "Gehalt AG", "category": "Salary"},
    ]
    base_res = compute_plus_analytics(
        portfolio={"total_cash": 5000.0, "total_net_worth": 5000.0},
        analytics={"current_month_income": 2500.0, "current_month_expenses": 500.0, "subscriptions": []},
        xray={},
        transactions=txs,
        manual_accounts={},
        goals=[],
        snapshots=[],
        safe_to_spend_config={"payday_cycle_enabled": False},
    )
    assert "payday_cycle" in base_res
    assert base_res["available_income"]["payday_cycle_enabled"] is False
    assert base_res["available_income"]["income_source"] != "payday_cycle"

    opt_in = compute_plus_analytics(
        portfolio={"total_cash": 5000.0, "total_net_worth": 5000.0},
        analytics={"current_month_income": 2500.0, "current_month_expenses": 500.0, "subscriptions": []},
        xray={},
        transactions=txs,
        manual_accounts={},
        goals=[],
        snapshots=[],
        safe_to_spend_config={"payday_cycle_enabled": True},
    )
    assert opt_in["available_income"]["payday_cycle_enabled"] is True
    assert opt_in["available_income"]["income_source"] == "payday_cycle"
