"""Tests for mutual FinTS <-> MoneyManager enrichment, IBAN stripping, and categorization."""

from __future__ import annotations

from custom_components.finance_hub.analytics import (
    categorize_transaction,
    extract_counterparty_fallback,
    is_internal_transfer,
)
from custom_components.finance_hub.dedup import deduplicate_transactions


def test_mutual_enrichment_fints_and_moneymanager_real_patterns() -> None:
    """MoneyManager clean title & category enrich matched FinTS/VISA transactions without duplicates."""
    txs = [
        {
            "id": "fints_aldi",
            "account_id": "ing_giro",
            "date": "2026-12-02",
            "amount": -81.59,
            "applicant_name": "VISA ALDI SUED",
            "purpose": "NR XXXX 9629 ZORNEDING DEKAUFUMSATZ30.11",
            "source": "fints",
        },
        {
            "id": "mm_aldi",
            "account_id": "mm:GPay",
            "date": "2026-11-30",
            "amount": -81.59,
            "applicant_name": "Aldi",
            "purpose": "Aldi",
            "mm_category": "Lebensmittel",
            "source": "moneymanager",
        },
        {
            "id": "fints_doktor",
            "account_id": "ing_giro",
            "date": "2026-12-01",
            "amount": -391.35,
            "applicant_name": "VISADOKTORABC.COM",
            "purpose": "NR XXXX 9629 CAMDEN GBKAUFUMSATZ27.11",
            "source": "fints",
        },
        {
            "id": "mm_doktor",
            "account_id": "mm:Giro",
            "date": "2026-11-27",
            "amount": -391.54,
            "applicant_name": "DoktorABC Cannabis",
            "purpose": "DoktorABC Cannabis",
            "mm_category": "Health",
            "source": "moneymanager",
        },
    ]

    res = deduplicate_transactions(txs)
    assert len(res) == 2
    by_id = {t["id"]: t for t in res}
    assert by_id["fints_aldi"]["display_name"] == "Aldi"
    assert by_id["fints_aldi"]["enriched_from"] == "moneymanager"
    assert extract_counterparty_fallback(by_id["fints_aldi"]) == "Aldi"
    assert by_id["fints_doktor"]["display_name"] == "DoktorABC Cannabis"
    assert categorize_transaction(by_id["fints_doktor"]) == "Health"


def test_glued_iban_cleanup_internal_topups_and_categories() -> None:
    """Glued IBANs are stripped, Revolut/GPay top-ups flagged internal, and real merchants categorized."""
    rent_tx = {
        "applicant_name": "DE86700905000000859176Gerhard Bachm",
        "purpose": "Miete 1. OG",
        "amount": -1000.0,
    }
    assert extract_counterparty_fallback(rent_tx) == "Gerhard Bachm"
    assert categorize_transaction(rent_tx) == "Housing"

    wp_tx = {
        "applicant_name": "",
        "purpose": "WP.ABRECHNUNG 0510122649001Kauf ISINIE00BM67HM91",
        "amount": -6961.25,
    }
    assert categorize_transaction(wp_tx) == "Investments"

    revolut_topup = {
        "applicant_name": "VISA REVOLUT**3289*",
        "purpose": "REVOLUT.COM LTKAUFUMSATZ",
        "amount": -120.0,
    }
    gpay_topup = {
        "applicant_name": "",
        "purpose": "Google Pay Top-Up by *3511",
        "amount": 120.0,
    }
    assert is_internal_transfer(revolut_topup, set()) is True
    assert is_internal_transfer(gpay_topup, set()) is True

    assert (
        categorize_transaction(
            {"applicant_name": "GETSAFE", "purpose": "Getsafe", "amount": -4.13}
        )
        == "Insurance"
    )
    assert (
        categorize_transaction(
            {
                "applicant_name": "VISA ORACLE AMERICA, INC.",
                "purpose": "",
                "amount": -0.88,
            }
        )
        == "Other"
    )
    assert (
        categorize_transaction(
            {"applicant_name": "Domaingebühr", "purpose": "Netcup", "amount": -0.13}
        )
        == "Subscriptions"
    )
    assert (
        categorize_transaction(
            {"applicant_name": "Rundfunk Beitrag", "purpose": "", "amount": -18.36}
        )
        == "Subscriptions"
    )
    assert (
        categorize_transaction(
            {
                "applicant_name": "TSV Zorneding Mitgliedschaft",
                "purpose": "",
                "amount": -10.96,
            }
        )
        == "Sports & Leisure"
    )
