"""Tests for Trade Republic Primary/Fallback deduplication in portfolio analytics."""

from __future__ import annotations

from custom_components.finance_hub.portfolio import compute_portfolio_analytics


def test_traderepublic_primary_deduplicates_psd2_cash() -> None:
    """When ha-traderepublic is healthy, PSD2 Trade Republic cash must not be double-counted."""
    fints_accounts = {
        "ing_giro": {
            "product_name": "Girokonto",
            "bank_name": "ING Deutschland",
            "balance": 1000.0,
        },
        "tr_psd2": {
            "product_name": "Trade Republic Cash",
            "bank_name": "Trade Republic",
            "balance": 7500.0,
        },
    }
    external_data = {
        "brokers": {
            "trade_republic": {
                "cash": 7500.0,
                "depot_value": 5000.0,
                "positions_count": 2,
                "available": True,
            }
        },
        "accounts": [
            {
                "name": "Trade Republic Cash",
                "broker": "Trade Republic",
                "type": "cash",
                "balance": 7500.0,
            }
        ],
        "positions": [],
        "total_cash": 7500.0,
        "total_depot": 5000.0,
    }
    res = compute_portfolio_analytics(
        fints_accounts=fints_accounts,
        fints_holdings_accounts={},
        external_data=external_data,
        manual_accounts={},
        asset_overrides={},
        ecb_deposit_rate=2.5,
    )
    assert res["total_cash"] == 8500.0
    assert res["provider_status"]["trade_republic"]["active"] == "ha-traderepublic"
    assert res["provider_status"]["trade_republic"]["fallback_available"] is True
    assert len(res["deduplicated_accounts"]) == 1


def test_traderepublic_psd2_fallback_when_primary_unavailable() -> None:
    """When ha-traderepublic is unavailable, PSD2 Trade Republic cash activates as fallback."""
    fints_accounts = {
        "ing_giro": {
            "product_name": "Girokonto",
            "bank_name": "ING Deutschland",
            "balance": 1000.0,
        },
        "tr_psd2": {
            "product_name": "Trade Republic Cash",
            "bank_name": "Trade Republic",
            "balance": 7500.0,
        },
    }
    external_data = {
        "brokers": {},
        "accounts": [],
        "positions": [],
        "total_cash": 0.0,
        "total_depot": 0.0,
    }
    res = compute_portfolio_analytics(
        fints_accounts=fints_accounts,
        fints_holdings_accounts={},
        external_data=external_data,
        manual_accounts={},
        asset_overrides={},
        ecb_deposit_rate=2.5,
    )
    assert res["total_cash"] == 8500.0
    assert res["provider_status"]["trade_republic"]["active"] == "psd2_fallback"
    assert len(res["deduplicated_accounts"]) == 0
    tr_ca = next(a for a in res["cash_accounts"] if a["broker"] == "Trade Republic")
    assert tr_ca["provider"] == "psd2_fallback"


def test_canonical_banks_depot_filter_and_pii_sanitization() -> None:
    """ING/ING Deutschland merge cleanly, 01_depot entries never leak into cash, and PII is scrubbed."""
    from custom_components.finance_hub.helpers import (
        sanitize_account_name,
        sanitize_connection_title,
    )

    fints_accounts = {
        "ing_de_giro": {
            "product_name": "Girokonto",
            "bank_name": "ING Deutschland",
            "iban": "DE51500105170000000781",
            "balance": 1000.0,
        },
        "ff_ing_giro": {
            "name": "XXX-0781",
            "bank_name": "ING",
            "iban": "DE51500105170000000781",
            "balance": 1050.0,
            "account_type": "02_cash",
        },
        "ff_ing_depot": {
            "name": "DE39500105178030740752",
            "bank_name": "ING",
            "iban": "DE39500105178030740752",
            "balance": 0.0,
            "account_type": "01_depot",
        },
    }
    res = compute_portfolio_analytics(
        fints_accounts=fints_accounts,
        fints_holdings_accounts={},
        external_data={
            "brokers": {},
            "accounts": [],
            "positions": [],
            "total_cash": 0.0,
            "total_depot": 0.0,
        },
        manual_accounts={},
        asset_overrides={},
        ecb_deposit_rate=2.5,
    )
    assert list(res["by_broker"].keys()) == ["ING"]
    assert len(res["cash_accounts"]) == 1
    assert res["cash_accounts"][0]["name"] == "Girokonto"
    assert (
        sanitize_connection_title("Trade Republic (+4917612345678)") == "Trade Republic"
    )
    assert sanitize_connection_title("Finanzfluss (user@example.com)") == "Finanzfluss"
    assert sanitize_connection_title("MoneyManager (192.0.2.10)") == "MoneyManager"
    assert sanitize_connection_title("FinTS 50010517 (ExampleUser)") == "ING"
    assert (
        sanitize_account_name(
            "Trading212 (Live) Cash", "Trading 212", "verrechnungskonto"
        )
        == "Trading 212 Verrechnungskonto"
    )
    assert (
        sanitize_account_name("Revolut (PSD2) Main", "Revolut", "girokonto")
        == "Revolut Main"
    )
    assert (
        sanitize_account_name("Alpaca (Paper) Cash", "Alpaca", "verrechnungskonto")
        == "Alpaca Verrechnungskonto"
    )
