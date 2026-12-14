"""Unit tests for Enable Banking (PSD2 / Open Banking) helpers and balance selection."""

from __future__ import annotations

from custom_components.finance_hub.enable_banking import (
    normalize_psd2_product_name,
    select_preferred_balance,
)
from custom_components.finance_hub.enable_banking_flow import (
    _extract_app_id_from_filename,
    _extract_auth_code,
    _validate_pem_private_key,
)


def test_select_preferred_balance_prefers_itav() -> None:
    balances = [
        {
            "balance_type": "CLBD",
            "balance_amount": {"amount": "100.00", "currency": "EUR"},
        },
        {
            "balance_type": "ITAV",
            "balance_amount": {"amount": "125.50", "currency": "EUR"},
        },
    ]
    chosen = select_preferred_balance(balances)
    assert chosen is not None
    assert chosen["balance_type"] == "ITAV"
    assert chosen["balance_amount"]["amount"] == "125.50"


def test_select_preferred_balance_falls_back_to_clbd() -> None:
    balances = [
        {
            "balance_type": "XPCD",
            "balance_amount": {"amount": "90.00", "currency": "EUR"},
        },
        {
            "balance_type": "CLBD",
            "balance_amount": {"amount": "100.00", "currency": "EUR"},
        },
    ]
    chosen = select_preferred_balance(balances)
    assert chosen is not None
    assert chosen["balance_type"] == "CLBD"


def test_extract_auth_code_and_app_id_and_pem_validation() -> None:
    assert (
        _extract_auth_code("https://localhost/callback?code=abc123&state=xyz")
        == "abc123"
    )
    assert _extract_auth_code("raw_code_456") == "raw_code_456"
    assert (
        _extract_app_id_from_filename("12345678-1234-5678-90ab-1234567890ab.pem")
        == "12345678-1234-5678-90ab-1234567890ab"
    )
    assert _extract_app_id_from_filename("my_key.pem") == ""
    assert _validate_pem_private_key("not a valid key") is False


def test_normalize_psd2_product_name() -> None:
    """Ensure raw PSD2 enums and owner-name echoes map to clean display labels."""
    assert (
        normalize_psd2_product_name("CHECKING_ACCOUNT", "Trade Republic")
        == "Checking Account"
    )
    assert (
        normalize_psd2_product_name("SAVINGS_ACCOUNT", "C24 Bank") == "Savings Account"
    )
    assert (
        normalize_psd2_product_name("Max Mustermann", "Revolut", "Max Mustermann")
        == "Revolut Account"
    )
    assert normalize_psd2_product_name("", "N26") == "N26 Account"
    assert normalize_psd2_product_name("CUSTOM_POCKET", "Bunq") == "Custom Pocket"
