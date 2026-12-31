"""Grocery Hub supermarket receipt ingestion and bank-booking reconciliation."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .hub_coordinator import HUB_COORDINATOR_KEY
from .mariadb_kv import HubStore
from .paperless_sync import find_matching_transaction

_LOGGER = logging.getLogger(__name__)
SERVICE_INGEST_RECEIPT = "ingest_receipt"
_SYNC_STORE_KEY = f"{DOMAIN}_grocery_receipts"


def _normalize_receipt(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize incoming supermarket receipt payload."""
    receipt_id = str(payload.get("receipt_id") or payload.get("id") or "").strip()
    if not receipt_id:
        return None
    provider = str(payload.get("provider") or "grocery").strip().lower()
    store_name = str(payload.get("store_name") or provider.upper()).strip()
    market = str(payload.get("market") or store_name).strip()
    raw_total = payload.get("total")
    try:
        total = round(float(raw_total), 2) if raw_total is not None else 0.0
    except (TypeError, ValueError):
        total = 0.0
    if total == 0.0:
        return None
    raw_date = str(payload.get("date") or "")[:10]
    tx_date = raw_date if len(raw_date) == 10 else date.today().isoformat()
    items = payload.get("items") or []
    return {
        "receipt_id": receipt_id,
        "provider": provider,
        "store_name": store_name,
        "market": market,
        "date": tx_date,
        "amount": -abs(total),
        "total": abs(total),
        "currency": str(payload.get("currency") or "EUR").upper(),
        "payment_method": str(payload.get("payment_method") or "card"),
        "merchant": store_name,
        "items": items if isinstance(items, list) else [],
        "discounts_total": payload.get("discounts_total"),
        "receipt_url": str(payload.get("receipt_url") or ""),
    }


def _apply_receipt_enrichment(tx: dict[str, Any], rec: dict[str, Any]) -> None:
    """Attach itemized supermarket receipt metadata to a Finance Hub transaction."""
    tx["receipt_id"] = rec["receipt_id"]
    tx["receipt_provider"] = rec["provider"]
    tx["receipt_store"] = rec["store_name"]
    tx["receipt_market"] = rec["market"]
    tx["receipt_items"] = rec["items"]
    tx["receipt_item_count"] = len(rec["items"])
    if rec.get("discounts_total") is not None:
        tx["receipt_discounts_total"] = rec["discounts_total"]
    if rec.get("receipt_url"):
        tx["receipt_url"] = rec["receipt_url"]
    if not tx.get("category") or str(tx.get("category")).lower() in (
        "uncategorized",
        "other",
        "sonstiges",
    ):
        tx["category"] = "Groceries"


async def async_ingest_grocery_receipt(
    hass: HomeAssistant,
    payload: dict[str, Any],
    *,
    history_store: Any | None = None,
) -> dict[str, Any]:
    """Ingest a supermarket receipt using hybrid bank-booking reconciliation.

    - Matching bank/card booking found: enriches it with itemized receipt lines
      (zero double-counting).
    - No matching booking (cash/pending): creates a deduplicated standalone
      transaction keyed by ``grocery_receipt:<provider>:<receipt_id>``.
    """
    rec = _normalize_receipt(payload)
    if rec is None:
        return {"status": "invalid", "error": "Missing receipt_id or non-zero total"}

    composite_key = f"{rec['provider']}:{rec['receipt_id']}"
    meta_store = HubStore(hass, 1, _SYNC_STORE_KEY)
    meta = await meta_store.async_load()
    synced_map: dict[str, Any] = dict(meta) if isinstance(meta, dict) else {}

    if composite_key in synced_map:
        return {
            "status": "duplicate",
            "receipt_id": rec["receipt_id"],
            "matched_tx_id": synced_map[composite_key].get("tx_id"),
        }

    hub_coord = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
    store = history_store
    if store is None:
        store = getattr(hub_coord, "history_store", None)
    if store is not None and hasattr(store, "async_load"):
        await store.async_load()

    existing_txs: list[dict[str, Any]] = []
    if store is not None and hasattr(store, "get_all_transactions"):
        existing_txs = list(store.get_all_transactions() or [])

    matched = find_matching_transaction(rec, existing_txs) if existing_txs else None
    if matched is not None:
        enriched = dict(matched)
        _apply_receipt_enrichment(enriched, rec)
        acct = str(enriched.get("account_id") or "grocery:matched")
        tx_id = str(enriched.get("id") or "")
        if store is not None and hasattr(store, "upsert_transactions"):
            store.upsert_transactions(
                acct, [enriched], source=str(enriched.get("source") or "bank")
            )
            if hasattr(store, "async_save"):
                await store.async_save()
            if hub_coord is not None and hasattr(hub_coord, "async_recompute"):
                await hub_coord.async_recompute()
        synced_map[composite_key] = {"status": "enriched", "tx_id": tx_id}
        await meta_store.async_save(synced_map)
        _LOGGER.debug(
            "Enriched Finance Hub tx %s with %s receipt %s",
            tx_id,
            rec["store_name"],
            rec["receipt_id"],
        )
        return {
            "status": "enriched",
            "receipt_id": rec["receipt_id"],
            "matched_tx_id": tx_id,
        }

    standalone_id = f"grocery_receipt:{composite_key}"
    standalone_tx: dict[str, Any] = {
        "id": standalone_id,
        "account_id": "grocery:receipts",
        "date": rec["date"],
        "amount": rec["amount"],
        "currency": rec["currency"],
        "applicant_name": rec["store_name"],
        "purpose": f"{rec['market']} ({len(rec['items'])} items)",
        "source": "grocery_hub",
        "status": "settled",
        "category": "Groceries",
    }
    _apply_receipt_enrichment(standalone_tx, rec)
    if store is not None and hasattr(store, "upsert_transactions"):
        store.upsert_transactions(
            "grocery:receipts", [standalone_tx], source="grocery_hub"
        )
        if hasattr(store, "async_save"):
            await store.async_save()
        if hub_coord is not None and hasattr(hub_coord, "async_recompute"):
            await hub_coord.async_recompute()

    synced_map[composite_key] = {"status": "created", "tx_id": standalone_id}
    await meta_store.async_save(synced_map)
    return {
        "status": "created",
        "receipt_id": rec["receipt_id"],
        "tx_id": standalone_id,
    }
