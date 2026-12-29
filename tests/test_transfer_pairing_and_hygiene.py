"""Tests for scored transfer pairing, reimbursements, and Unclear review queue."""

from __future__ import annotations

from custom_components.finance_hub.analytics import compute_cashflow_analytics
from custom_components.finance_hub.transfer_pairing import (
    build_unclear_queue,
    compute_transfer_pairing,
    score_transfer_pair,
)


def test_score_and_auto_pair_internal_transfer() -> None:
    accounts = {
        "giro": {"id": "giro", "name": "ING Giro", "iban": "DE11111111111111111111"},
        "tg": {"id": "tg", "name": "ING Tagesgeld", "iban": "DE22222222222222222222"},
    }
    tx_out = {"id": "a1", "account_id": "giro", "date": "2026-12-01", "amount": -500.0, "applicant_name": "ING Tagesgeld", "purpose": "Umbuchung", "counterparty_iban": "DE22222222222222222222"}
    tx_in = {"id": "a2", "account_id": "tg", "date": "2026-12-01", "amount": 500.0, "applicant_name": "ING Giro", "purpose": "Umbuchung", "counterparty_iban": "DE11111111111111111111"}
    assert score_transfer_pair(tx_out, tx_in, accounts) >= 80
    res = compute_transfer_pairing([tx_out, tx_in], accounts)
    assert res["paired_ids"] == {"a1", "a2"}
    assert res["uncertain_pairs"] == []


def test_paypal_settlement_and_uncertain_pair() -> None:
    accounts = {
        "bank": {"id": "bank", "name": "DKB Giro"},
        "pp": {"id": "pp", "name": "PayPal"},
    }
    bank_tx = {"id": "b1", "account_id": "bank", "date": "2026-12-02", "amount": -49.90, "applicant_name": "PayPal Europe", "purpose": "Ihr Einkauf bei Shop"}
    pp_tx = {"id": "p1", "account_id": "pp", "date": "2026-12-02", "amount": 49.90, "applicant_name": "PayPal Europe S.a.r.l."}
    assert score_transfer_pair(bank_tx, pp_tx, accounts) >= 80

    # Generic ambiguous pair across non-PayPal accounts (score 50..79)
    acc2 = {"a": {"id": "a", "name": "Bank A"}, "b": {"id": "b", "name": "Bank B"}}
    u_out = {"id": "u1", "account_id": "a", "date": "2026-12-01", "amount": -75.0, "applicant_name": "Unbekannt", "purpose": "Transfer"}
    u_in = {"id": "u2", "account_id": "b", "date": "2026-12-02", "amount": 75.0, "applicant_name": "Jemand", "purpose": "Ausgleich"}
    sc = score_transfer_pair(u_out, u_in, acc2)
    assert 55 <= sc < 80
    paired = compute_transfer_pairing([u_out, u_in], acc2)
    assert len(paired["uncertain_pairs"]) == 1


def test_reimbursement_offsets_category_and_unclear_queue_hides_merchant() -> None:
    txs = [
        {"id": "e1", "date": "2026-12-05", "amount": -100.0, "applicant_name": "REWE", "purpose": "Einkauf"},
        {"id": "r1", "date": "2026-12-06", "amount": 40.0, "applicant_name": "Alice", "purpose": "Anteil Einkauf"},
        {"id": "u1", "date": "2026-12-07", "amount": -25.0, "applicant_name": "Mystery Shop", "purpose": "Card"},
        {"id": "h1", "date": "2026-12-08", "amount": -15.0, "applicant_name": "Hidden Cafe", "purpose": "Coffee"},
    ]
    res = compute_cashflow_analytics(
        txs,
        own_ibans=set(),
        reimbursements={"r1": {"category": "Groceries"}},
    )
    assert res["by_category"]["Groceries"] == 60.0
    assert res["monthly_income"] == 0.0

    q = build_unclear_queue(
        txs,
        uncertain_pairs=[],
        hidden_merchants=["hidden cafe"],
        categorize_fn=lambda t: "Groceries" if "REWE" in t["applicant_name"] else "Other",
    )
    keys = [m["merchant_key"] for m in q["uncategorized_merchants"]]
    assert "mystery shop" in keys
    assert "hidden cafe" not in keys
