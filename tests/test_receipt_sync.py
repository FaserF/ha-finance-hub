"""Tests for Grocery Hub -> Finance Hub receipt ingestion & reconciliation."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.receipt_sync import async_ingest_grocery_receipt


class _FakeStore:
    """In-memory Store stub compatible with conftest.py storage patches."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self.data: dict[str, Any] = dict(initial or {})
        self.saved: list[dict[str, Any]] = []

    async def async_load(self) -> dict[str, Any]:
        return dict(self.data)

    async def async_save(self, data: dict[str, Any]) -> None:
        self.data = dict(data)
        self.saved.append(dict(data))


@pytest.mark.asyncio
async def test_ingest_receipt_enriches_matching_bank_tx() -> None:
    """Matching bank/card booking is enriched without creating a duplicate tx."""
    hass = MagicMock()
    hass.data = {}
    store = MagicMock()
    store.get_all_transactions.return_value = [
        {
            "id": "bank_tx_1",
            "account_id": "DE123",
            "date": "2026-12-18",
            "amount": -24.50,
            "applicant_name": "LIDL SAGT DANKE",
            "purpose": "Kartenzahlung Lidl",
            "source": "fints",
        }
    ]
    store.async_load = AsyncMock()
    store.async_save = AsyncMock()
    fake = _FakeStore()

    with patch(
        "custom_components.finance_hub.receipt_sync.HubStore",
        return_value=fake,
    ):
        res = await async_ingest_grocery_receipt(
            hass,
            {
                "receipt_id": "lidl_99",
                "provider": "lidl",
                "store_name": "Lidl",
                "market": "Lidl Zorneding",
                "date": "2026-12-18",
                "total": 24.50,
                "items": [{"name": "Milch", "price": 1.19}],
            },
            history_store=store,
        )

    assert res["status"] == "enriched"
    assert res["matched_tx_id"] == "bank_tx_1"
    saved_tx = store.upsert_transactions.call_args.args[1][0]
    assert saved_tx["category"] == "Groceries"
    assert saved_tx["receipt_id"] == "lidl_99"
    assert saved_tx["receipt_item_count"] == 1


@pytest.mark.asyncio
async def test_ingest_receipt_creates_standalone_for_cash() -> None:
    """Unmatched cash receipt creates a deduplicated standalone transaction."""
    hass = MagicMock()
    hass.data = {}
    store = MagicMock()
    store.get_all_transactions.return_value = []
    store.async_load = AsyncMock()
    store.async_save = AsyncMock()
    fake = _FakeStore()

    with patch(
        "custom_components.finance_hub.receipt_sync.HubStore",
        return_value=fake,
    ):
        res = await async_ingest_grocery_receipt(
            hass,
            {
                "receipt_id": "penny_42",
                "provider": "penny",
                "store_name": "PENNY",
                "date": "2026-12-19",
                "total": 12.34,
                "items": [{"name": "Brot", "price": 2.49}],
            },
            history_store=store,
        )

    assert res["status"] == "created"
    assert res["tx_id"] == "grocery_receipt:penny:penny_42"
    saved_tx = store.upsert_transactions.call_args.args[1][0]
    assert saved_tx["amount"] == -12.34
    assert saved_tx["category"] == "Groceries"


@pytest.mark.asyncio
async def test_ingest_receipt_deduplicates() -> None:
    """Already-ingested receipt returns duplicate without writing."""
    hass = MagicMock()
    hass.data = {}
    store = MagicMock()
    store.async_load = AsyncMock()
    fake = _FakeStore({"lidl:lidl_99": {"status": "enriched", "tx_id": "bank_tx_1"}})

    with patch(
        "custom_components.finance_hub.receipt_sync.HubStore",
        return_value=fake,
    ):
        res = await async_ingest_grocery_receipt(
            hass,
            {
                "receipt_id": "lidl_99",
                "provider": "lidl",
                "store_name": "Lidl",
                "date": "2026-12-18",
                "total": 24.50,
            },
            history_store=store,
        )
    assert res["status"] == "duplicate"
    store.upsert_transactions.assert_not_called()
