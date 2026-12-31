"""Shared persistence helpers for SQLite and MariaDB backends."""

from __future__ import annotations

import json
from typing import Any

MANAGED_TX_SOURCES: tuple[str, ...] = (
    "manual",
    "paperless_pending",
    "manual_recurring",
)

TX_METADATA_KEYS: tuple[str, ...] = (
    "mm_category",
    "display_name",
    "mm_note",
    "detail",
    "user_edited",
    "reviewed",
    "reviewed_at",
    "paperless_doc_id",
    "paperless_url",
    "paperless_title",
    "paperless_matched_at",
    "paperless_match_score",
    "paperless_match_method",
    "invoice_ref",
    "doc_kind",
    "gross_amount",
    "net_amount",
    "vat_amount",
    "vendor_iban",
    "gross_salary",
    "net_salary",
    "receipt_id",
    "receipt_provider",
    "receipt_store",
    "receipt_items",
    "receipt_url",
    "receipt_subtotal",
    "receipt_matched_at",
    "discounts_total",
    "tags",
)


def serialize_tx_metadata(tx: dict[str, Any]) -> str:
    """Encode rich enrichment/user metadata fields as JSON, or '' if empty."""
    meta = {k: tx[k] for k in TX_METADATA_KEYS if k in tx and tx[k] is not None}
    return json.dumps(meta, ensure_ascii=False) if meta else ""


def apply_tx_metadata(tx_dict: dict[str, Any], raw_json: Any) -> dict[str, Any]:
    """Decode metadata_json string and merge onto a loaded transaction dict."""
    if not raw_json or not isinstance(raw_json, str):
        return tx_dict
    try:
        parsed = json.loads(raw_json)
    except (ValueError, TypeError):
        return tx_dict
    if isinstance(parsed, dict):
        for k, v in parsed.items():
            if v is not None:
                tx_dict.setdefault(k, v)
    return tx_dict


def safe_float_or_none(val: Any) -> float | None:
    """Parse an optional numeric value (e.g. interest_rate) into float or None."""
    if val is None or str(val).strip() == "":
        return None
    try:
        return round(float(val), 4)
    except (ValueError, TypeError):
        return None


async def async_hydrate_hub_store(
    hass: Any,
    options: dict[str, Any],
    store_data: dict[str, Any],
) -> bool:
    """Load history from MariaDB or local SQLite and merge into store_data.

    Returns True when hydration succeeded (or local SQLite backend is active).
    """
    from .const import (
        CONF_MARIADB_DATABASE,
        CONF_MARIADB_ENABLED,
        CONF_MARIADB_HOST,
        CONF_MARIADB_PASSWORD,
        CONF_MARIADB_PORT,
        CONF_MARIADB_USER,
        DEFAULT_MARIADB_DATABASE,
        DEFAULT_MARIADB_HOST,
        DEFAULT_MARIADB_PORT,
        DEFAULT_MARIADB_USER,
    )
    from .hub_coordinator_helpers import hydrate_store_from_db
    from .local_db import async_load_history_from_local_db
    from .mariadb_sync import async_load_history_from_mariadb

    mariadb_on = bool(options.get(CONF_MARIADB_ENABLED, False))
    loaded = (
        await async_load_history_from_mariadb(
            hass,
            host=str(options.get(CONF_MARIADB_HOST, DEFAULT_MARIADB_HOST)),
            port=int(options.get(CONF_MARIADB_PORT, DEFAULT_MARIADB_PORT)),
            database=str(options.get(CONF_MARIADB_DATABASE, DEFAULT_MARIADB_DATABASE)),
            user=str(options.get(CONF_MARIADB_USER, DEFAULT_MARIADB_USER)),
            password=str(options.get(CONF_MARIADB_PASSWORD, "")),
        )
        if mariadb_on
        else await async_load_history_from_local_db(hass)
    )
    if isinstance(loaded, dict):
        hydrate_store_from_db(store_data, loaded)
        return True
    return not mariadb_on
