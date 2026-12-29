"""Tests for contract & insurance lifecycle, cadences, splits, and fuzzy merges."""

from __future__ import annotations

from datetime import date

from custom_components.finance_hub.contracts_lifecycle import (
    compute_cancellation_deadline,
    enrich_contracts_lifecycle,
)
from custom_components.finance_hub.smart_recurring import detect_smart_subscriptions


def test_cancellation_deadline_and_auto_renew_rollover() -> None:
    meta = {
        "status": "confirmed",
        "contract_end_date": "2026-10-01",
        "notice_period_days": 30,
        "auto_renew_months": 12,
        "remind_cancellation": True,
    }
    deadline, days_left, level = compute_cancellation_deadline(meta, date(2027, 8, 25))
    assert deadline == date(2027, 9, 1)
    assert days_left == 7
    assert level == "7d"


def test_enrich_contracts_split_reject_reimbursement_and_insurances() -> None:
    subs = [
        {"merchant_key": "allianz haftpflicht", "name": "Allianz Haftpflicht", "amount": 120.0, "cadence": "yearly", "monthly_cost": 10.0, "category": "Insurance", "last_date": "2026-01-10"},
        {"merchant_key": "spotify", "name": "Spotify", "amount": 12.0, "cadence": "monthly", "monthly_cost": 12.0, "category": "Subscriptions", "last_date": "2026-12-01"},
        {"merchant_key": "spam sub", "name": "Spam Sub", "amount": 9.99, "cadence": "monthly", "monthly_cost": 9.99, "category": "Subscriptions", "last_date": "2026-12-01"},
    ]
    txs = [
        {"id": "t1", "date": "2026-01-10", "amount": -120.0, "applicant_name": "Allianz Haftpflicht"},
        {"id": "t2", "date": "2026-12-01", "amount": -12.0, "applicant_name": "Spotify"},
        {"id": "rb", "date": "2026-12-05", "amount": 6.0, "applicant_name": "Friend Spotify"},
    ]
    meta = {
        "allianz haftpflicht": {"status": "confirmed", "contract_end_date": "2027-01-10", "notice_period_days": 30, "remind_cancellation": True, "insurance_meta": {"managed_via": "broker", "types": ["haftpflicht"]}},
        "spotify": {"status": "confirmed", "share_pct": 50.0},
        "spam sub": {"status": "rejected"},
    }
    reimbs = {"rb": {"category": "Subscriptions", "contract_key": "spotify"}}

    contracts, _merges, ins = enrich_contracts_lifecycle(
        subs, txs, meta, reimbs, today=date(2026, 12, 10)
    )
    keys = {c["merchant_key"] for c in contracts}
    assert "spam sub" not in keys
    spotify = next(c for c in contracts if c["merchant_key"] == "spotify")
    # (12 - 6 reimbursement) * 50% = 3.0
    assert spotify["effective_monthly_cost"] == 3.0
    assert ins["count"] == 1
    assert ins["monthly_total"] == 10.0
    missing_ids = {m["id"] for m in ins["missing_checklist"]}
    assert "liability" not in missing_ids
    assert "household" in missing_ids


def test_fuzzy_merge_candidate_for_overdue_contract() -> None:
    subs = [
        {"merchant_key": "vodafone gmbh", "name": "Vodafone GmbH", "amount": 40.0, "cadence": "monthly", "monthly_cost": 40.0, "category": "Utilities", "last_date": "2026-09-15"},
    ]
    txs = [
        {"id": "old", "date": "2026-09-15", "amount": -40.0, "applicant_name": "Vodafone GmbH"},
        {"id": "new", "date": "2026-11-20", "amount": -42.0, "applicant_name": "Vodafone DE"},
    ]
    meta = {"vodafone gmbh": {"status": "confirmed"}}
    _contracts, merges, _ins = enrich_contracts_lifecycle(subs, txs, meta, {}, today=date(2026, 12, 10))
    assert len(merges) == 1
    assert merges[0]["candidate_key"] == "vodafone de"


def test_bimonthly_and_everyday_card_guard() -> None:
    txs = [
        {"date": "2026-06-01", "amount": -50.0, "applicant_name": "Stadtwerke Wasser"},
        {"date": "2026-08-01", "amount": -50.0, "applicant_name": "Stadtwerke Wasser"},
        {"date": "2026-10-01", "amount": -50.0, "applicant_name": "Stadtwerke Wasser"},
        {"date": "2026-11-01", "amount": -4.5, "applicant_name": "Bäcker Müller"},
        {"date": "2026-12-01", "amount": -4.5, "applicant_name": "Bäcker Müller"},
    ]
    subs = detect_smart_subscriptions(
        txs,
        set(),
        is_internal_fn=lambda _t, _i: False,
        categorize_fn=lambda _t: "Utilities",
    )
    keys = {s["merchant_key"]: s["cadence"] for s in subs}
    assert keys.get("stadtwerke wasser") == "bimonthly"
    assert "bäcker müller" not in keys
