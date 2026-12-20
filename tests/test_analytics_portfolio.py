"""Tests for multi-broker discovery, persistent history, cashflow, and portfolio analytics."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from custom_components.finance_hub.analytics import (
    categorize_transaction,
    compute_cashflow_analytics,
    detect_subscriptions,
    is_internal_transfer,
)
from custom_components.finance_hub.analytics_sensor import ANALYTICS_SENSOR_DESCRIPTIONS
from custom_components.finance_hub.discovery import (
    async_discover_nginx_wealth_ui,
    discover_external_brokers,
)
from custom_components.finance_hub.history_store import (
    FinTSHistoryStore,
    compute_transaction_id,
    parse_csv_transactions,
)
from custom_components.finance_hub.portfolio import (
    classify_asset,
    compute_portfolio_analytics,
)


def test_csv_parsers_and_dedup() -> None:
    """Verify Revolut CSV and ING CSV parsing plus deterministic IDs."""
    revolut_csv = (
        "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
        "CARD_PAYMENT,Current,2026-12-01 10:00:00,2026-12-01 10:05:00,REWE Markt,-42.50,0.00,EUR,COMPLETED,500.00\n"
    )
    txs = parse_csv_transactions(revolut_csv, "revolut_csv", "revolut_eur")
    assert len(txs) == 1
    assert txs[0]["date"] == "2026-12-01"
    assert txs[0]["amount"] == -42.50
    assert txs[0]["applicant_name"] == "REWE Markt"
    assert txs[0]["id"] == compute_transaction_id("revolut_eur", txs[0])

    ing_csv = (
        "Umsatzanzeige;ING\n"
        "Buchung;Valuta;Auftraggeber/Empfänger;Buchungstext;Verwendungszweck;Betrag;Währung\n"
        "02.12.2026;02.12.2026;Max Mustermann;Gutschrift;Gehalt Dezember;3.200,00;EUR\n"
    )
    ing_txs = parse_csv_transactions(ing_csv, "ing_csv", "DE51000000000000000081")
    assert len(ing_txs) == 1
    assert ing_txs[0]["date"] == "2026-12-02"
    assert ing_txs[0]["amount"] == 3200.0


def test_internal_transfer_and_cashflow_analytics() -> None:
    """Verify internal transfers are excluded from income/expenses and subscriptions detected."""
    own_ibans = {"DE51000000000000000081", "DE62000000000000000009"}
    txs = [
        {
            "account_id": "DE51000000000000000081",
            "date": "2026-12-01",
            "amount": 3000.0,
            "purpose": "Gehalt Dezember",
            "applicant_name": "Employer GmbH",
        },
        {
            "account_id": "DE51000000000000000081",
            "date": "2026-12-02",
            "amount": -500.0,
            "purpose": "Umbuchung auf DE62000000000000000009",
            "applicant_name": "ING Extra-Konto",
        },
        {
            "account_id": "DE51000000000000000081",
            "date": "2026-12-03",
            "amount": -300.0,
            "purpose": "Einzahlung Trade Republic",
            "applicant_name": "Trade Republic Bank",
        },
        {
            "account_id": "DE51000000000000000081",
            "date": "2026-12-05",
            "amount": -100.0,
            "purpose": "Einkauf",
            "applicant_name": "REWE",
        },
        {
            "account_id": "DE51000000000000000081",
            "date": "2026-11-05",
            "amount": -15.99,
            "purpose": "Netflix Abo",
            "applicant_name": "Netflix",
        },
        {
            "account_id": "DE51000000000000000081",
            "date": "2026-12-05",
            "amount": -15.99,
            "purpose": "Netflix Abo",
            "applicant_name": "Netflix",
        },
    ]

    assert is_internal_transfer(txs[1], own_ibans) is True
    assert is_internal_transfer(txs[2], own_ibans) is True
    assert is_internal_transfer(txs[3], own_ibans) is False
    assert categorize_transaction(txs[3]) == "Groceries"

    subs = detect_subscriptions(txs, own_ibans)
    assert len(subs) == 1
    assert subs[0]["cadence"] == "monthly"
    assert subs[0]["monthly_cost"] == 15.99

    res = compute_cashflow_analytics(
        txs,
        own_ibans=own_ibans,
        budgets={"Groceries": 400.0},
        reference_month="2026-12",
    )
    assert res["monthly_income"] == 3000.0
    assert res["monthly_expenses"] == 115.99
    assert res["excluded_internal_transfers"] == 2
    assert res["monthly_savings_rate"] == 96.1
    assert res["budget_total_limit"] == 400.0
    assert res["budget_total_spent"] == 100.0
    assert res["budget_total_remaining"] == 300.0


def test_discovery_and_portfolio_analytics() -> None:
    """Verify Trade Republic + Trading 212 discovery, asset classification, and Top/Flop."""
    tr_entry = SimpleNamespace(
        entry_id="tr_1",
        title="Trade Republic",
        disabled_by=None,
        runtime_data=SimpleNamespace(
            data={
                "available_cash": 1000.0,
                "exemption_total": 1000.0,
                "exemption_used": 250.0,
                "holdings": [
                    {
                        "isin": "IE00B4L5Y983",
                        "name": "iShares Core MSCI World UCITS ETF",
                        "quantity": 10,
                        "price": 100.0,
                        "market_value": 1000.0,
                        "acquisition_price": 80.0,
                        "profit_loss": 200.0,
                        "profit_loss_percent": 25.0,
                    },
                    {
                        "isin": "XF000BTC0017",
                        "name": "Bitcoin",
                        "quantity": 0.01,
                        "price": 80000.0,
                        "market_value": 800.0,
                        "acquisition_price": 60000.0,
                        "profit_loss": 200.0,
                        "profit_loss_percent": 33.33,
                    },
                ],
            }
        ),
    )
    t212_entry = SimpleNamespace(
        entry_id="t212_1",
        title="Trading 212",
        disabled_by=None,
        runtime_data=SimpleNamespace(
            data=SimpleNamespace(
                cash_available=200.0,
                cash_in_pies=50.0,
                invested=500.0,
                total_value=800.0,
                positions={
                    "AAPL_US_EQ": SimpleNamespace(
                        ticker="AAPL",
                        name="Apple Inc.",
                        quantity=2,
                        current_price=200.0,
                        market_value=400.0,
                        average_price=150.0,
                        profit_loss=100.0,
                        profit_loss_percent=33.33,
                    ),
                    "CVX_US_EQ": SimpleNamespace(
                        ticker="CVX",
                        name="Chevron Corp.",
                        quantity=1,
                        current_price=150.0,
                        market_value=150.0,
                        average_price=200.0,
                        profit_loss=-50.0,
                        profit_loss_percent=-25.0,
                    ),
                },
            )
        ),
    )

    hass = MagicMock()
    hass.data = {}
    hass.config_entries.async_entries.side_effect = lambda dom: {
        "traderepublic": [tr_entry],
        "trading212": [t212_entry],
    }.get(dom, [])

    ext = discover_external_brokers(hass)
    assert ext["total_cash"] == 1250.0
    assert ext["total_depot"] == 2350.0
    assert len(ext["positions"]) == 4

    portfolio = compute_portfolio_analytics(
        fints_accounts={"DE51": {"balance": 5000.0}},
        fints_holdings_accounts={},
        external_data=ext,
        manual_accounts={"revolut": {"balance": 500.0, "type": "cash"}},
        inflation_rate=2.0,
    )
    assert portfolio["total_cash"] == 6750.0
    assert portfolio["total_depot"] == 2350.0
    assert portfolio["total_net_worth"] == 9100.0
    assert portfolio["etfs_total"] == 1000.0
    assert portfolio["crypto_total"] == 800.0
    assert portfolio["stocks_total"] == 550.0
    assert portfolio["top_stock"]["ticker"] == "AAPL"
    assert portfolio["flop_stock"]["ticker"] == "CVX"
    assert portfolio["exemption_order_remaining"] == 750.0
    assert (
        classify_asset(
            {"isin": "IE00B4L5Y983", "name": "Test"}, {"IE00B4L5Y983": "stock"}
        )
        == "stock"
    )


def test_default_enabled_vs_disabled_entities() -> None:
    """Ensure core entities are enabled by default and niche entities are disabled by default."""
    by_key = {d.key: d for d in ANALYTICS_SENSOR_DESCRIPTIONS}
    assert by_key["aggregated_net_worth"].entity_registry_enabled_default is True
    assert by_key["monthly_savings_rate"].entity_registry_enabled_default is True
    assert by_key["top_stock"].entity_registry_enabled_default is True
    assert (
        by_key["inflation_adjusted_net_worth"].entity_registry_enabled_default is False
    )
    assert by_key["budget_total_remaining"].entity_registry_enabled_default is True
    assert by_key["subscriptions_monthly_cost"].entity_registry_enabled_default is False
    assert (
        by_key["aggregated_transaction_count"].entity_registry_enabled_default is False
    )


async def test_history_store_upsert_dedup() -> None:
    """Verify FinTSHistoryStore deduplicates identical transactions."""
    hass = MagicMock()
    store = FinTSHistoryStore(hass, "entry_1")
    txs = [
        {
            "date": "2026-12-01",
            "amount": -10.0,
            "purpose": "Coffee",
            "applicant_name": "Cafe",
        }
    ]
    assert store.upsert_transactions("DE51", txs) == 1
    assert store.upsert_transactions("DE51", txs) == 0
    assert len(store.get_all_transactions()) == 1


async def test_discover_nginx_wealth_ui() -> None:
    """Verify auto-discovery of NGINX addon Ingress URL when wealth_ui.enabled is True."""

    class _FakeResp:
        def __init__(self, payload: dict) -> None:
            self.status = 200
            self._payload = payload

        async def json(self) -> dict:
            return self._payload

        async def __aenter__(self) -> _FakeResp:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

    class _FakeSession:
        def get(self, url: str, **_kwargs: object) -> _FakeResp:
            if url.endswith("/addons"):
                return _FakeResp(
                    {
                        "data": {
                            "addons": [{"slug": "605cee21_nginx", "state": "started"}]
                        }
                    }
                )
            return _FakeResp(
                {
                    "data": {
                        "ingress_entry": "/api/hassio_ingress/abc123",
                        "options": {
                            "wealth_ui": {"enabled": True, "base_path": "/wealth"}
                        },
                    }
                }
            )

    hass = MagicMock()
    with (
        patch.dict("os.environ", {"SUPERVISOR_TOKEN": "tok"}),
        patch(
            "custom_components.finance_hub.discovery.async_get_clientsession",
            return_value=_FakeSession(),
        ),
        patch(
            "custom_components.finance_hub.discovery.get_url",
            return_value="https://ha.example.com",
        ),
    ):
        url_default = await async_discover_nginx_wealth_ui(hass)
        url = await async_discover_nginx_wealth_ui(hass, allow_supervisor_api=True)
    assert url_default is None
    assert url == "https://ha.example.com/api/hassio_ingress/abc123/wealth/"


def test_detect_subscriptions_clusters_multi_policy_and_strips_prefixes() -> None:
    """Multiple policies under one merchant and VISA-prefixed charges should both be detected."""
    from custom_components.finance_hub.analytics import detect_subscriptions

    txs = [
        {
            "date": "2026-10-03",
            "amount": -9.99,
            "applicant_name": "INSURANCE_CO",
            "purpose": "Policy A",
        },
        {
            "date": "2026-11-03",
            "amount": -9.99,
            "applicant_name": "INSURANCE_CO",
            "purpose": "Policy A",
        },
        {
            "date": "2026-12-03",
            "amount": -9.99,
            "applicant_name": "INSURANCE_CO",
            "purpose": "Policy A",
        },
        {
            "date": "2026-11-03",
            "amount": -4.99,
            "applicant_name": "INSURANCE_CO",
            "purpose": "Policy B",
        },
        {
            "date": "2026-12-03",
            "amount": -4.99,
            "applicant_name": "INSURANCE_CO",
            "purpose": "Policy B",
        },
        {
            "date": "2026-11-07",
            "amount": -5.00,
            "applicant_name": "VISA CLOUD PROVIDER INC.",
            "purpose": "Cloud",
        },
        {
            "date": "2026-12-07",
            "amount": -5.00,
            "applicant_name": "VISA CLOUD PROVIDER INC.",
            "purpose": "Cloud",
        },
    ]
    subs = detect_subscriptions(txs, set())
    assert len(subs) == 3
    total_monthly = round(sum(s["monthly_cost"] for s in subs), 2)
    assert total_monthly == 19.98


def test_classify_cash_account_type_traderepublic_checking_fallback() -> None:
    """Trade Republic PSD2 Checking Account fallback must classify as verrechnungskonto."""
    from custom_components.finance_hub.portfolio import classify_cash_account_type

    assert (
        classify_cash_account_type("Checking Account", "Trade Republic")
        == "verrechnungskonto"
    )
    assert classify_cash_account_type("Girokonto", "ING Deutschland") == "girokonto"


def test_internal_transfer_matches_reversed_owner_name() -> None:
    """Owner name 'MUSTERMANN, MAX' must match applicant 'Max Mustermann'."""
    from custom_components.finance_hub.analytics import is_internal_transfer

    tx = {
        "account_id": "DE89370400440532013000",
        "amount": 1500.0,
        "applicant_name": "Max Mustermann",
        "purpose": "",
    }
    assert is_internal_transfer(tx, set(), {"MUSTERMANN, MAX"}) is True


def test_detect_subscriptions_skips_groceries_and_strips_ibans() -> None:
    """Groceries must not count as subscriptions and leading IBANs must be stripped."""
    from custom_components.finance_hub.analytics import detect_subscriptions

    txs = [
        {
            "date": "2026-10-01",
            "amount": -850.0,
            "applicant_name": "DE00123456780000000001Erika Musterfrau",
            "purpose": "Miete",
        },
        {
            "date": "2026-11-01",
            "amount": -850.0,
            "applicant_name": "DE00123456780000000001Erika Musterfrau",
            "purpose": "Miete",
        },
        {
            "date": "2026-12-01",
            "amount": -850.0,
            "applicant_name": "DE00123456780000000001Erika Musterfrau",
            "purpose": "Miete",
        },
        {
            "date": "2026-11-02",
            "amount": -45.0,
            "applicant_name": "VISA ALDI SUED             ",
            "purpose": "Einkauf",
        },
        {
            "date": "2026-12-02",
            "amount": -46.50,
            "applicant_name": "VISA ALDI SUED             ",
            "purpose": "Einkauf",
        },
    ]
    subs = detect_subscriptions(txs, set())
    assert len(subs) == 1
    assert subs[0]["name"] == "Erika Musterfrau"
    assert subs[0]["monthly_cost"] == 850.0
