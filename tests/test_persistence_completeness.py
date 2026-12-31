"""Tests for FinTSHistoryStore persistence completeness, non-destructive merge, and DB parity."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.finance_hub.history_store import FinTSHistoryStore
from custom_components.finance_hub.hub_coordinator_helpers import (
    _KV_KEYS,
    hydrate_store_from_db,
)
from custom_components.finance_hub.local_db import (
    _load_local_history_sync,
    _sync_local_history_sync,
)


def _make_hass() -> Any:
    hass = MagicMock()
    hass.config.path = lambda *parts: "/tmp/" + "/".join(parts)
    return hass


@pytest.mark.asyncio
async def test_history_store_async_load_preserves_dynamic_keys() -> None:
    """All dynamic user/cache keys must survive restart reload."""
    hass = _make_hass()
    store = FinTSHistoryStore(hass, "portfolio_hub")
    stored = {
        "transactions": {"t1": {"id": "t1", "date": "2026-12-01", "amount": -10.0}},
        "exclusions": [{"item_type": "tx", "item_id": "t1"}],
        "quarantine_queue": {"q1": {"reason": "outlier"}},
        "financial_goals": [{"id": "g1", "name": "House", "target_amount": 50000}],
        "recurring_rules": [{"id": "r1", "title": "Rent", "amount": -800}],
        "position_tags": {"IE00B4L5Y983": ["core"]},
        "safe_to_spend_config": {"reserve": 2000},
        "reviewed_tx_ids": ["t1"],
        "provider_lkg_cache": {"traderepublic": {"depot": 1000}},
        "ai_insights": {"summary": "OK"},
        "inflation_cache": {"rate": 2.1},
        "ecb_deposit_cache": {"rate": 3.0},
        "snapshot_migration_version": 2,
        "ff_backfill_last_run": "2026-12-01T00:00:00+00:00",
        "sent_cancel_alerts": [["c1", "2026-12-31"]],
    }
    store._store.async_load = AsyncMock(return_value=stored)  # type: ignore[method-assign]
    await store.async_load()

    for key, val in stored.items():
        assert store.data[key] == val, f"Dropped key on async_load: {key}"


def test_upsert_transactions_preserves_user_paperless_and_receipt_fields() -> None:
    """Overlapping bank sync must not wipe MM edits, Paperless links, or Grocery receipts."""
    store = FinTSHistoryStore(_make_hass(), "portfolio_hub")
    store.data["transactions"]["tx-1"] = {
        "id": "tx-1",
        "tx_id": "tx-1",
        "account_id": "acc-1",
        "date": "2026-12-01",
        "amount": -42.5,
        "currency": "EUR",
        "purpose": "REWE SAGT DANKE",
        "applicant_name": "REWE",
        "source": "fints",
        "mm_category": "Groceries",
        "category": "Groceries",
        "display_name": "REWE Markt",
        "mm_note": "Weekly shop",
        "payment_method": "Visa",
        "is_internal": False,
        "reviewed": True,
        "paperless_doc_id": 77,
        "paperless_url": "https://paperless/77",
        "invoice_ref": "INV-77",
        "receipt_id": "rcpt-9",
        "receipt_provider": "rewe",
        "receipt_items": [{"name": "Milk", "price": 1.29}],
    }

    added = store.upsert_transactions(
        "acc-1",
        [
            {
                "id": "tx-1",
                "account_id": "acc-1",
                "date": "2026-12-01",
                "amount": -42.5,
                "currency": "EUR",
                "purpose": "REWE SAGT DANKE",
                "applicant_name": "",
                "source": "fints",
            }
        ],
        source="fints",
    )
    assert added == 0
    tx = store.data["transactions"]["tx-1"]
    assert tx["applicant_name"] == "REWE"
    assert tx["mm_category"] == "Groceries"
    assert tx["display_name"] == "REWE Markt"
    assert tx["mm_note"] == "Weekly shop"
    assert tx["payment_method"] == "Visa"
    assert tx["reviewed"] is True
    assert tx["paperless_doc_id"] == 77
    assert tx["invoice_ref"] == "INV-77"
    assert tx["receipt_id"] == "rcpt-9"
    assert tx["receipt_items"] == [{"name": "Milk", "price": 1.29}]


def test_history_store_delete_helpers() -> None:
    """Manual accounts, rules, budgets, and asset overrides support deletion."""
    store = FinTSHistoryStore(_make_hass(), "portfolio_hub")
    store.upsert_manual_account("m1", "Cash", 100.0)
    assert store.delete_manual_account("m1") is True
    assert store.delete_manual_account("m1") is False

    store.set_category_rule("rewe", "Groceries")
    assert store.delete_category_rule("REWE") is True
    assert store.delete_category_rule("rewe") is False

    store.set_budget("Food", 400.0)
    assert store.delete_budget("Food") is True
    assert store.delete_budget("Food") is False

    store.set_asset_override("ie00b4l5y983", "etf")
    assert store.delete_asset_override("IE00B4L5Y983") is True
    assert store.delete_asset_override("IE00B4L5Y983") is False


def test_hydrate_store_from_db_includes_kv_inflation_and_interest_overrides() -> None:
    """hydrate_store_from_db copies newly tracked _KV_KEYS, inflation_cache, and interest_rate_overrides."""
    for expected in (
        "reviewed_tx_ids",
        "snapshot_migration_version",
        "ff_backfill_last_run",
        "ecb_deposit_cache",
        "interest_rate_overrides",
        "sent_cancel_alerts",
    ):
        assert expected in _KV_KEYS

    store_data: dict[str, Any] = {
        "transactions": {},
        "snapshots": {},
        "manual_accounts": {},
        "budgets": {},
        "asset_overrides": {},
        "category_rules": [],
    }
    hydrate_store_from_db(
        store_data,
        {
            "reviewed_tx_ids": ["t1"],
            "snapshot_migration_version": 2,
            "inflation_cache": {"rate": 2.3},
            "interest_rate_overrides": {"acc-1": 3.5},
        },
    )
    assert store_data["reviewed_tx_ids"] == ["t1"]
    assert store_data["snapshot_migration_version"] == 2
    assert store_data["inflation_cache"] == {"rate": 2.3}
    assert store_data["interest_rate_overrides"] == {"acc-1": 3.5}


def test_local_db_roundtrip_exclusions_extra_kv_metadata_and_edits(tmp_path: Path) -> None:
    """SQLite backend must persist exclusions, extra_kv, is_internal, metadata_json, interest_rate, and tx edits."""
    db_file = str(tmp_path / "finance_hub.db")
    portfolio: dict[str, Any] = {
        "total_net_worth": 1000.0,
        "total_cash": 500.0,
        "total_depot": 500.0,
        "etfs_total": 500.0,
        "stocks_total": 0.0,
        "crypto_total": 0.0,
        "etc_total": 0.0,
        "all_positions": [],
    }
    tx_v1 = {
        "id": "m-tx-1",
        "account_id": "acc-1",
        "date": "2026-12-01",
        "amount": -20.0,
        "currency": "EUR",
        "purpose": "Initial",
        "applicant_name": "",
        "source": "manual",
        "is_internal": True,
        "mm_note": "Note v1",
        "paperless_doc_id": 55,
    }
    _sync_local_history_sync(
        db_path=db_file,
        portfolio=portfolio,
        transactions=[tx_v1],
        own_ibans=set(),
        manual_accounts={
            "m1": {"id": "m1", "name": "Savings", "balance": 500.0, "type": "tagesgeld", "currency": "EUR", "interest_rate": 3.25}
        },
        category_rules=[],
        budgets={},
        extra_kv={"reviewed_tx_ids": ["m-tx-1"], "financial_goals": [{"id": "g1"}]},
        exclusions=[{"item_type": "tx", "item_id": "x1", "reason": "dup", "status": "excluded", "payload": {"k": 1}}],
        repaired_snapshots={"2026-12-01": {"net_worth": 1000.0, "total_cash": 500.0, "total_depot": 500.0, "incomplete": True}},
        record_today_snapshot=False,
    )
    loaded = _load_local_history_sync(db_file)
    assert loaded["transactions"]["m-tx-1"]["is_internal"] is True
    assert loaded["transactions"]["m-tx-1"]["mm_note"] == "Note v1"
    assert loaded["transactions"]["m-tx-1"]["paperless_doc_id"] == 55
    assert loaded["manual_accounts"]["m1"]["interest_rate"] == 3.25
    assert loaded["snapshots"]["2026-12-01"]["incomplete"] is True
    assert loaded["reviewed_tx_ids"] == ["m-tx-1"]
    assert loaded["financial_goals"] == [{"id": "g1"}]
    assert loaded["exclusions"][0]["item_id"] == "x1"

    # Update manual tx mutable columns and ensure ON CONFLICT updates them
    tx_v2 = {**tx_v1, "amount": -35.0, "purpose": "Updated purpose", "date": "2026-12-02"}
    _sync_local_history_sync(
        db_path=db_file,
        portfolio=portfolio,
        transactions=[tx_v2],
        own_ibans=set(),
        manual_accounts={},
        category_rules=[],
        budgets={},
        record_today_snapshot=False,
    )
    loaded2 = _load_local_history_sync(db_file)
    assert loaded2["transactions"]["m-tx-1"]["amount"] == -35.0
    assert loaded2["transactions"]["m-tx-1"]["purpose"] == "Updated purpose"
    assert loaded2["transactions"]["m-tx-1"]["date"] == "2026-12-02"


def test_parse_mt940_transactions() -> None:
    """parse_csv_transactions supports mt940 STA payloads via mt940 library."""
    from unittest.mock import patch

    from custom_components.finance_hub.history_store import parse_csv_transactions

    fake_tx = MagicMock()
    fake_amt = MagicMock()
    fake_amt.amount = -49.90
    fake_amt.currency = "EUR"
    fake_tx.data = {
        "amount": fake_amt,
        "date": "2026-12-10",
        "purpose": "Stromabschlag",
        "applicant_name": "Stadtwerke",
    }
    fake_stmt = MagicMock()
    fake_stmt.transactions = [fake_tx]
    fake_mt940 = MagicMock()
    fake_mt940.parse.return_value = [fake_stmt]
    with patch.dict("sys.modules", {"mt940": fake_mt940}):
        out = parse_csv_transactions(":20:START", "mt940", "DE001")
    assert len(out) == 1
    assert out[0]["amount"] == -49.9
    assert out[0]["source"] == "import_mt940"
    assert out[0]["purpose"] == "Stromabschlag"

