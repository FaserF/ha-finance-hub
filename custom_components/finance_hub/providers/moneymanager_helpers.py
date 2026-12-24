"""Parsing, exceptions, and extractor helpers for MoneyManager PC Manager."""

from __future__ import annotations

import ast
import json
import logging
import re
from typing import Any

_LOGGER = logging.getLogger(__name__)

CONNECTION_TYPE_MONEYMANAGER = "native_moneymanager"
DEFAULT_MM_HOST = "127.0.0.1"
DEFAULT_MM_PORT = 8888
MM_STORAGE_PREFIX = "finance_hub_mm"


class MoneyManagerAuthError(Exception):
    """Exception indicating MoneyManager authentication failure."""


class MoneyManagerConnectionError(Exception):
    """Exception indicating MoneyManager connection failure."""


class MoneyManagerResponseError(Exception):
    """Exception indicating invalid MoneyManager response payload."""


def safe_float(val: Any) -> float | None:
    """Safely convert string or numeric value to rounded float."""
    if val is None:
        return None
    try:
        return round(float(str(val).replace(",", "").strip()), 2)
    except (ValueError, TypeError):
        return None


def parse_js_object(js_text: str) -> dict[str, Any]:
    """Parse JavaScript object notation / loose JSON returned by MoneyManager."""
    cleaned = js_text.strip()
    if not cleaned:
        return {}
    try:
        val = json.loads(cleaned)
        if isinstance(val, dict):
            return val
    except ValueError as _exc:
        logging.getLogger(__name__).debug(
            "Ignored exception in moneymanager_helpers.py: %s", _exc
        )

    try:
        normalized = re.sub(r"([{\[,]\s*)([a-zA-Z_0-9]+)\s*:", r'\1"\2":', cleaned)
        normalized = re.sub(r"'([^']*)'", r'"\1"', normalized)
        normalized = normalized.replace("':null'", ":null").replace('":null"', ":null")
        val = json.loads(normalized)
        if isinstance(val, dict):
            return val
    except ValueError as err:
        _LOGGER.debug("MoneyManager regex JSON normalization failed: %s", err)

    try:
        py_repr = re.sub(r"([{\[,]\s*)([a-zA-Z_0-9]+)\s*:", r'\1"\2":', cleaned)
        py_repr = (
            py_repr.replace(":true", ":True")
            .replace(":false", ":False")
            .replace(":null", ":None")
        )
        result = ast.literal_eval(py_repr)
        if isinstance(result, dict):
            return result
    except (ValueError, SyntaxError) as err:
        raise MoneyManagerResponseError(
            f"Failed to parse MoneyManager response: {err}"
        ) from err

    raise MoneyManagerResponseError("Response was not a valid dictionary structure")


def extract_moneymanager_accounts(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract normalized cash/debt accounts from MoneyManager dashboard data."""
    dashboard = data.get("dashboard_data") or {}
    out: list[dict[str, Any]] = []
    for item in dashboard.get("assetRatio") or []:
        name = str(item.get("assetName") or "").strip()
        bal = safe_float(item.get("assetMoney"))
        if not name or bal is None:
            continue
        out.append(
            {
                "name": name,
                "broker": "MoneyManager",
                "balance": bal,
                "currency": "EUR",
                "provider": "moneymanager",
                "account_category": "girokonto",
            }
        )
    return out


def extract_moneymanager_transactions(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize MoneyManager transactions into finance_hub ledger format."""
    txs: list[dict[str, Any]] = []
    for raw in data.get("transactions") or []:
        if not isinstance(raw, dict):
            continue
        date_str = str(raw.get("mbDate") or "")[:10]
        raw_amt = safe_float(raw.get("mbCash"))
        if not date_str or raw_amt is None:
            continue
        in_out = str(raw.get("inOutType") or "").lower()
        code = str(raw.get("inOutCode") or "")
        is_transfer = in_out == "transfer" or code == "2"
        is_income = in_out == "income" or code == "0"
        amount = abs(raw_amt) if is_income else -abs(raw_amt)
        note = str(raw.get("mbContent") or "").strip()
        detail = str(raw.get("mbDetailContent") or "").strip()
        cat = str(raw.get("mbCategory") or "").strip()
        pay_type = str(raw.get("payType") or "").strip()
        currency = str(raw.get("currency") or "EUR").strip() or "EUR"
        book = str(raw.get("mbid") or raw.get("assetId") or "").strip()
        purpose = f"{note} ({detail})".strip(" ()") if detail else note
        txs.append(
            {
                "id": f"mm_{raw.get('id') or f'{date_str}_{amount}_{note[:16]}'}",
                "date": date_str,
                "amount": round(amount, 2),
                "currency": currency,
                "applicant_name": note or pay_type or "MoneyManager",
                "purpose": purpose or cat,
                "account_id": f"mm:{pay_type or 'cash'}",
                "source": "moneymanager",
                "mm_category": cat,
                "payment_method": pay_type or "Bargeld",
                "note": note,
                "detail": detail,
                "book": book,
                "is_internal": is_transfer,
            }
        )
    return txs
