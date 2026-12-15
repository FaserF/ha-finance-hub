"""Tests for universal JSON category rules, custom override merging, and payment_method enrichment."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.finance_hub import analytics
from custom_components.finance_hub.analytics import (
    categorize_transaction,
    extract_payment_method,
)
from custom_components.finance_hub.dedup import deduplicate_transactions
from custom_components.finance_hub.providers.moneymanager import (
    extract_moneymanager_transactions,
)


def test_generic_json_rules_categorize_common_merchants() -> None:
    """Repo default JSON categorizes standard DACH/global merchants without personal entries."""
    assert (
        categorize_transaction({"applicant_name": "REWE Markt", "purpose": "Einkauf"})
        == "Groceries"
    )
    assert (
        categorize_transaction(
            {"applicant_name": "DB Vertrieb", "purpose": "Deutschlandticket"}
        )
        == "Transport"
    )
    assert (
        categorize_transaction(
            {"applicant_name": "Oracle America", "purpose": "Cloud Trial"}
        )
        == "Other"
    )


def test_custom_server_rules_override_merged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Optional server-side JSON extends universal rules without polluting the repo."""
    custom_file = tmp_path / "custom_rules.json"
    custom_file.write_text(
        json.dumps(
            {
                "categories": {"Salary": ["custom_employer_xyz"]},
                "mm_category_map": {"honorar": "Salary"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("FINANCE_HUB_CATEGORY_RULES_PATH", str(custom_file))
    internal, cats, mm_map = analytics._load_universal_rules()
    assert "umbuchung" in internal
    assert mm_map["honorar"] == "Salary"
    assert any(cat == "Salary" and "custom_employer_xyz" in kws for cat, kws in cats)


def test_extract_payment_method_and_moneymanager_attributes() -> None:
    """MoneyManager attributes and payment_method are preserved across providers."""
    mm_txs = extract_moneymanager_transactions(
        {
            "transactions": [
                {
                    "id": "42",
                    "mbDate": "2026-11-30",
                    "mbCash": 81.59,
                    "inOutType": "expense",
                    "mbContent": "Aldi",
                    "mbDetailContent": "Wocheneinkauf",
                    "mbCategory": "Lebensmittel",
                    "payType": "GPay",
                    "currency": "EUR",
                    "mbid": "book_main",
                }
            ]
        }
    )
    assert len(mm_txs) == 1
    tx = mm_txs[0]
    assert tx["payment_method"] == "GPay"
    assert tx["note"] == "Aldi"
    assert tx["detail"] == "Wocheneinkauf"
    assert tx["currency"] == "EUR"
    assert tx["book"] == "book_main"
    assert extract_payment_method(tx) == "GPay"
    assert extract_payment_method({"purpose": "PP.1234.PP . Spotify"}) == "PayPal"
    assert (
        extract_payment_method({"purpose": "SEPA Lastschrift Miete"})
        == "SEPA Lastschrift"
    )
    assert extract_payment_method({"purpose": "Normaler Umsatz"}) == "Bankkonto"


def test_paypal_passthrough_and_mm_enrichment() -> None:
    """PayPal pass-through bank debits are flagged internal and MM enriches payment_method."""
    txs = [
        {
            "id": "pp_1",
            "date": "2026-11-28",
            "amount": -29.99,
            "account_id": "paypal:user@example.com",
            "bank_name": "PayPal",
            "applicant_name": "Streaming Co",
            "purpose": "Subscription",
            "source": "psd2",
        },
        {
            "id": "bank_1",
            "date": "2026-11-29",
            "amount": -29.99,
            "account_id": "DE11111111111111111111",
            "bank_name": "ING",
            "applicant_name": "PayPal Europe S.a.r.l.",
            "purpose": "PP.9999.PP . Streaming",
            "source": "fints",
        },
        {
            "id": "mm_1",
            "date": "2026-11-28",
            "amount": -29.99,
            "account_id": "mm:PayPal",
            "applicant_name": "Streaming Abo",
            "purpose": "Streaming Abo (Monatlich)",
            "detail": "Monatlich",
            "payment_method": "PayPal",
            "mm_category": "Monatliches",
            "source": "moneymanager",
        },
    ]
    deduped = deduplicate_transactions(txs)
    by_id = {t["id"]: t for t in deduped}
    assert "mm_1" not in by_id
    assert by_id["bank_1"]["is_internal"] is True
    assert by_id["bank_1"]["dedup_reason"] == "paypal_passthrough"
    assert by_id["pp_1"]["enriched_from"] == "moneymanager"
    assert by_id["pp_1"]["payment_method"] == "PayPal"


def test_rechnungsabschluss_is_internal_and_interest_override() -> None:
    """MoneyManager card settlements are internal and account interest overrides apply."""
    from custom_components.finance_hub.analytics import is_internal_transfer
    from custom_components.finance_hub.portfolio import resolve_account_interest_rate

    assert is_internal_transfer(
        {
            "purpose": "Rechnungsabschluss",
            "category": "Zahlung/Kreditkarte",
            "applicant_name": "Kreditkarte",
            "amount": -4428.98,
        },
        set(),
    )
    rate, src = resolve_account_interest_rate(
        "Revolut EUR",
        "Revolut",
        None,
        2.25,
        rate_overrides={"Revolut EUR": 1.75},
    )
    assert rate == 1.75
    assert src == "configured"
