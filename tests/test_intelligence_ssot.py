"""Unit tests for permanent LKG cache, quarantine guard, annual split-linking, auto-budgets, and AI hygiene."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.finance_hub.ai_insights import _is_excluded_from_stats
from custom_components.finance_hub.analytics import (
    compute_auto_budgets,
    compute_cashflow_analytics,
)
from custom_components.finance_hub.dedup import deduplicate_transactions
from custom_components.finance_hub.provider_cache import (
    ProviderCacheManager,
    repair_corrupted_snapshots,
)


def test_permanent_lkg_cache_serves_stale_after_7_days() -> None:
    old_ts = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    store: dict = {
        "provider_lkg_cache": {
            "fints": {
                "entry_1": {
                    "updated_at": old_ts,
                    "data": {
                        "bank_name": "ING",
                        "accounts": [{"iban": "DE00", "balance": 1234.56}],
                    },
                }
            }
        }
    }
    mgr = ProviderCacheManager(store)
    resolved = mgr.resolve_fints_entry("entry_1", "ING", None)
    assert resolved is not None
    assert resolved["accounts"][0]["balance"] == 1234.56
    assert mgr.provider_health["ING"]["status"] == "offline_lkg"
    assert mgr.provider_health["ING"]["stale"] is True
    assert mgr.provider_health["ING"]["reason"] == "stale_lkg_cache"


def test_repair_corrupted_snapshots_quarantines_dip_and_spike() -> None:
    store: dict = {}
    snaps = {
        "2026-12-12": {
            "net_worth": 460000.0,
            "total_cash": 12000.0,
            "total_depot": 448000.0,
            "etfs_total": 266000.0,
            "stocks_total": 175000.0,
            "crypto_total": 7000.0,
        },
        "2026-12-15": {
            "net_worth": 121.87,
            "total_cash": 85.69,
            "total_depot": 36.18,
            "etfs_total": 0.0,
            "stocks_total": 36.18,
            "crypto_total": 0.0,
        },
        "2026-12-16": {
            "net_worth": 458000.0,
            "total_cash": 14000.0,
            "total_depot": 444000.0,
            "etfs_total": 265000.0,
            "stocks_total": 172000.0,
            "crypto_total": 7000.0,
        },
        "2026-12-19": {
            "net_worth": 559913.94,
            "total_cash": 94806.95,
            "total_depot": 465106.99,
            "etfs_total": 273000.0,
            "stocks_total": 185000.0,
            "crypto_total": 7000.0,
        },
        "2026-12-20": {
            "net_worth": 469000.0,
            "total_cash": 14000.0,
            "total_depot": 455000.0,
            "etfs_total": 273000.0,
            "stocks_total": 175000.0,
            "crypto_total": 7000.0,
        },
    }
    count = repair_corrupted_snapshots(snaps, store_data=store)
    assert count == 2
    assert snaps["2026-12-15"]["net_worth"] == 459000.0
    assert snaps["2026-12-19"]["total_cash"] == 14000.0
    assert "snapshot:2026-12-15" in store["quarantine_queue"]
    assert store["quarantine_queue"]["snapshot:2026-12-19"]["reason"] == "spike"

    # Respect restored items on subsequent pass
    store["quarantine_queue"]["snapshot:2026-12-19"]["status"] = "restored"
    snaps["2026-12-19"]["net_worth"] = 559913.94
    assert repair_corrupted_snapshots(snaps, store_data=store) == 0
    assert snaps["2026-12-19"]["net_worth"] == 559913.94


def test_dedup_links_annual_split_and_kaufumsatz_lag() -> None:
    txs = [
        {
            "id": "fints_108",
            "date": "2026-11-27",
            "amount": -108.43,
            "source": "fints",
            "account_id": "DE51500105175448220781",
            "applicant_name": "VISA GOOGLE*GOOGLE ONE",
            "purpose": "NR XXXX 9629 IRELAND IEKAUFUMSATZ25.11 108.43",
        },
        {
            "id": "mm_904",
            "date": "2026-11-25",
            "amount": -9.04,
            "source": "moneymanager",
            "account_id": "mm:Kreditkarte",
            "applicant_name": "Google AI Pro Abo 12M Vertrag",
            "purpose": "Insgesamt 108,43€ Black Friday Offer",
        },
        {
            "id": "fints_99",
            "date": "2026-10-16",
            "amount": -99.99,
            "source": "fints",
            "account_id": "DE51500105175448220781",
            "applicant_name": "VISAGOOGLE*GOOGLE ONE",
            "purpose": "NR XXXX 9629 IRELAND IEKAUFUMSATZ13.10 99.99",
        },
        {
            "id": "mm_100",
            "date": "2026-10-13",
            "amount": -100.00,
            "source": "moneymanager",
            "account_id": "mm:Kreditkarte",
            "applicant_name": "Google AI Ultra Account 1M",
            "purpose": "Google AI Ultra Account 1M",
        },
    ]
    out = deduplicate_transactions(txs)
    ids = {t["id"] for t in out}
    assert "fints_108" in ids
    assert "mm_904" not in ids
    linked = next(t for t in out if t["id"] == "fints_108")
    assert linked["amortize_months"] == 12
    assert linked["dedup_reason"] == "annual_split_linked"
    assert "fints_99" in ids
    assert "mm_100" not in ids


def test_auto_budgets_and_exclusions() -> None:
    txs = [
        {"id": "g1", "date": "2026-10-05", "amount": -100.0, "applicant_name": "Aldi"},
        {"id": "g2", "date": "2026-11-05", "amount": -120.0, "applicant_name": "Aldi"},
        {"id": "ex1", "date": "2026-11-10", "amount": -999.0, "applicant_name": "Aldi"},
        {
            "id": "inv1",
            "date": "2026-11-12",
            "amount": -5000.0,
            "applicant_name": "Wertpapierabrechnung",
            "purpose": "WP.ABRECHNUNG",
        },
    ]
    budgets = compute_auto_budgets(
        txs,
        {"Housing": 1000.0},
        excluded_tx_ids={"ex1"},
        months=6,
    )
    assert budgets["Housing"] == 1000.0
    assert "Groceries" in budgets
    assert budgets["Groceries"] < 200.0
    assert "Investments" not in budgets

    stats = compute_cashflow_analytics(
        txs,
        own_ibans=set(),
        budgets=budgets,
        reference_month="2026-11",
        excluded_tx_ids={"ex1"},
    )
    assert stats["current_month_expenses"] == 120.0


def test_ai_insights_excludes_noise() -> None:
    assert _is_excluded_from_stats({"source": "paperless_pending", "amount": -50.0})
    assert _is_excluded_from_stats({"is_internal": True, "amount": -50.0})
    assert _is_excluded_from_stats({"amount": 0.0, "applicant_name": "Hold"})
    assert _is_excluded_from_stats(
        {"amount": -773.46, "purpose": "WP.ABRECHNUNG ANTHROPIC"}
    )
    assert not _is_excluded_from_stats(
        {"amount": -99.99, "applicant_name": "Google One"}
    )
