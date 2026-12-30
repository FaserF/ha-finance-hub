"""Synchronous FinTS account, holdings, and transaction fetch helpers."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from fints.exceptions import (
    FinTSClientPINError,
    FinTSClientTemporaryAuthError,
    FinTSSCARequiredError,
    FinTSUnsupportedOperation,
)
from homeassistant.exceptions import HomeAssistantError

from .helpers import mask_iban, normalize_fints_tx

_LOGGER = logging.getLogger(__name__)


def extract_fints_bank_messages(obj: Any) -> str:
    """Safely extract redacted HIRMG/HIRMS bank response codes and texts from a FinTS object."""
    import re

    messages: list[str] = []
    # Support FinTS client objects exposing _pending_responses, response, or find_segments
    sources = [obj]
    for attr in ("response", "init_tan_response", "_last_response"):
        val = getattr(obj, attr, None)
        if val is not None:
            sources.append(val)
    seen: set[str] = set()
    for src in sources:
        find_segs = getattr(src, "find_segments", None)
        if callable(find_segs):
            for seg_name in ("HIRMG", "HIRMS"):
                try:
                    segs = find_segs(seg_name)
                except Exception:  # noqa: BLE001
                    continue
                for seg in segs or []:
                    for resp in getattr(seg, "responses", None) or []:
                        code = str(getattr(resp, "code", "") or "").strip()
                        text = str(getattr(resp, "text", "") or "").strip()
                        if not code and not text:
                            continue
                        # Redact IBANs before exposing bank messages
                        redacted = re.sub(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,26}\b", "[IBAN]", text)
                        entry = f"[{code}] {redacted}".strip()
                        if entry not in seen:
                            seen.add(entry)
                            messages.append(entry)
        elif hasattr(src, "responses"):
            for resp in getattr(src, "responses", None) or []:
                code = str(getattr(resp, "code", "") or "").strip()
                text = str(getattr(resp, "text", "") or "").strip()
                redacted = re.sub(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,26}\b", "[IBAN]", text)
                entry = f"[{code}] {redacted}".strip()
                if entry and entry not in seen:
                    seen.add(entry)
                    messages.append(entry)
    return "; ".join(messages[:5])


def fetch_holdings_account_data(
    client: Any,
    acc: Any,
    *,
    iban: str,
    account_number: str,
    bic: str,
    blz: str,
    acc_type: Any,
    product_name: str,
    owner_name: str,
    today: date,
) -> tuple[dict[str, Any], float]:
    """Fetch and normalize holdings data for a single FinTS depot account."""
    depot_holdings: list[dict[str, Any]] = []
    depot_value = 0.0
    depot_currency = "EUR"

    try:
        raw_holdings = client.get_holdings(acc)
        if isinstance(raw_holdings, list):
            for h in raw_holdings:
                isin = getattr(h, "ISIN", "") or ""
                h_name = getattr(h, "name", "") or "Securities"
                pieces = float(getattr(h, "pieces", 0.0) or 0.0)
                m_val = float(getattr(h, "market_value", 0.0) or 0.0)
                t_val = float(getattr(h, "total_value", 0.0) or (pieces * m_val))
                curr = getattr(h, "value_symbol", "EUR") or "EUR"
                val_date = str(getattr(h, "valuation_date", "") or today)

                acq_price = getattr(h, "acquisitionprice", None)
                acq_float = float(acq_price) if acq_price is not None else None
                profit_loss = None
                profit_loss_pct = None
                if acq_float and acq_float > 0 and pieces > 0:
                    cost_basis = pieces * acq_float
                    profit_loss = round(t_val - cost_basis, 2)
                    profit_loss_pct = round(((t_val / cost_basis) - 1.0) * 100, 2)

                depot_holdings.append(
                    {
                        "isin": isin,
                        "name": h_name,
                        "pieces": pieces,
                        "market_value": m_val,
                        "total_value": t_val,
                        "currency": curr,
                        "valuation_date": val_date,
                        "acquisition_price": acq_float,
                        "profit_loss": profit_loss,
                        "profit_loss_percent": profit_loss_pct,
                    }
                )
                depot_value += t_val
                depot_currency = curr
    except (
        FinTSClientPINError,
        FinTSClientTemporaryAuthError,
        FinTSSCARequiredError,
    ):
        raise
    except Exception as err:
        _LOGGER.warning(
            "Failed to fetch holdings for depot (%s): %s",
            product_name or "Depot",
            err,
        )

    return (
        {
            "account_number": account_number,
            "iban": iban,
            "bic": bic,
            "blz": blz,
            "type": acc_type or "holdings",
            "product_name": product_name or "Depot",
            "owner_name": owner_name,
            "total_value": round(depot_value, 2),
            "currency": depot_currency,
            "holdings": depot_holdings,
            "holdings_count": len(depot_holdings),
        },
        depot_value,
    )


def fetch_balance_account_data(
    client: Any,
    acc: Any,
    *,
    iban: str,
    account_number: str,
    bic: str,
    subaccount: str,
    blz: str,
    acc_type: Any,
    product_name: str,
    owner_name: str,
    today: date,
    tx_start: date,
    fetch_transactions: bool,
) -> tuple[dict[str, Any], float, str]:
    """Fetch balance, transactions, and scheduled debits for a single FinTS account."""
    balance_amount = 0.0
    currency = "EUR"
    balance_date = str(today)
    balance_status = "ok"

    try:
        bal_obj = client.get_balance(acc)
        if bal_obj is not None:
            if hasattr(bal_obj, "amount"):
                amt = bal_obj.amount
                if hasattr(amt, "amount"):
                    balance_amount = float(amt.amount)
                    currency = getattr(amt, "currency", "EUR") or "EUR"
                else:
                    balance_amount = float(amt)
            if hasattr(bal_obj, "date") and bal_obj.date:
                balance_date = str(bal_obj.date)
            if hasattr(bal_obj, "status") and bal_obj.status:
                balance_status = str(bal_obj.status)
    except (
        FinTSClientPINError,
        FinTSClientTemporaryAuthError,
        FinTSSCARequiredError,
    ):
        raise
    except Exception as err:
        _LOGGER.warning(
            "Failed to fetch balance for %s: %s",
            product_name or acc_type or "account",
            err,
        )
        balance_status = f"error: {err}"

    tx_list: list[dict[str, Any]] = []
    if fetch_transactions:
        try:
            raw_txs = client.get_transactions(acc, start_date=tx_start, end_date=today)
            if isinstance(raw_txs, list):
                tx_list = [normalize_fints_tx(tx, currency) for tx in raw_txs]
        except (FinTSUnsupportedOperation, Exception) as err:
            _LOGGER.debug(
                "Transactions not available or failed for %s: %s",
                product_name or acc_type or "account",
                err,
            )
        if not tx_list and any(
            kw in f"{product_name} {acc_type}".lower()
            for kw in ("credit", "kredit", "visa", "mastercard")
        ):
            try:
                cc_txs = client.get_credit_card_transactions(
                    acc, start_date=tx_start, end_date=today
                )
                if isinstance(cc_txs, list):
                    tx_list = [normalize_fints_tx(tx, currency) for tx in cc_txs]
            except (FinTSUnsupportedOperation, Exception) as _exc:
                logging.getLogger(__name__).debug(
                    "Ignored exception in client_sync.py: %s", _exc
                )

    tx_list.sort(key=lambda t: t.get("date", ""), reverse=True)
    from .analytics_rules import pick_last_transaction

    last_tx = pick_last_transaction(tx_list)

    debits_list: list[dict[str, Any]] = []
    try:
        raw_debits = client.get_scheduled_debits(acc)
        if isinstance(raw_debits, list):
            debits_list = [{"description": str(d)} for d in raw_debits]
    except (
        FinTSClientPINError,
        FinTSClientTemporaryAuthError,
        FinTSSCARequiredError,
    ):
        raise
    except (FinTSUnsupportedOperation, Exception) as _exc:
        logging.getLogger(__name__).debug(
            "Ignored exception in client_sync.py: %s", _exc
        )

    return (
        {
            "iban": iban,
            "bic": bic,
            "account_number": account_number,
            "subaccount": subaccount,
            "blz": blz,
            "type": acc_type or "balance",
            "product_name": product_name,
            "owner_name": owner_name,
            "balance": balance_amount,
            "currency": currency,
            "balance_date": balance_date,
            "status": balance_status,
            "credit_limit": 0.0,
            "available": balance_amount,
            "transactions": tx_list,
            "last_transaction": last_tx,
            "scheduled_debits": debits_list,
            "scheduled_debits_count": len(debits_list),
        },
        balance_amount,
        currency,
    )


def sync_get_account_transactions(
    client: Any,
    iban: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[dict[str, Any]]:
    """Retrieve normalized transactions for a single account."""
    accounts = client.get_sepa_accounts()
    target_account = next(
        (acc for acc in accounts if acc.iban == iban or acc.accountnumber == iban),
        None,
    )
    if target_account is None:
        raise HomeAssistantError(f"Account matching {mask_iban(iban)} not found.")

    raw_txs = client.get_transactions(
        target_account, start_date=start_date, end_date=end_date
    )
    results = []
    if isinstance(raw_txs, list):
        for tx in raw_txs:
            data = getattr(tx, "data", {}) if hasattr(tx, "data") else {}
            amt_val = 0.0
            curr = "EUR"
            amt_obj = data.get("amount")
            if amt_obj is not None:
                if hasattr(amt_obj, "amount"):
                    amt_val = float(amt_obj.amount)
                    curr = getattr(amt_obj, "currency", "EUR") or "EUR"
                elif isinstance(amt_obj, (int, float)):
                    amt_val = float(amt_obj)
            results.append(
                {
                    "iban": iban,
                    "amount": amt_val,
                    "currency": curr,
                    "date": str(data.get("date") or data.get("entry_date") or ""),
                    "purpose": str(
                        data.get("purpose") or data.get("remittance_information") or ""
                    ),
                    "applicant_name": str(
                        data.get("applicant_name") or data.get("name") or ""
                    ),
                }
            )
    return results


def sync_get_account_holdings(
    client: Any, account_identifier: str
) -> list[dict[str, Any]]:
    """Retrieve depot securities holdings for a single account."""
    accounts = client.get_sepa_accounts()
    target_account = next(
        (
            acc
            for acc in accounts
            if acc.iban == account_identifier or acc.accountnumber == account_identifier
        ),
        None,
    )
    if target_account is None:
        raise HomeAssistantError(
            f"Depot / Holdings account '{mask_iban(account_identifier)}' not found."
        )

    raw_holdings = client.get_holdings(target_account)
    results = []
    for h in raw_holdings if isinstance(raw_holdings, list) else []:
        pieces = float(getattr(h, "pieces", 0.0) or 0.0)
        m_val = float(getattr(h, "market_value", 0.0) or 0.0)
        acq_price = getattr(h, "acquisitionprice", None)
        results.append(
            {
                "isin": getattr(h, "ISIN", "") or "",
                "name": getattr(h, "name", "") or "Securities",
                "pieces": pieces,
                "market_value": m_val,
                "total_value": float(
                    getattr(h, "total_value", 0.0) or (pieces * m_val)
                ),
                "currency": getattr(h, "value_symbol", "EUR") or "EUR",
                "valuation_date": str(getattr(h, "valuation_date", "") or date.today()),
                "acquisition_price": float(acq_price)
                if acq_price is not None
                else None,
            }
        )
    return results
