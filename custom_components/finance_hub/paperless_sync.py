"""Paperless-ngx document ingestion and hybrid transaction reconciliation for Finance Hub."""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

_AMOUNT_LABELS = r"(?:(?<!netto[\s\-])gesamtbetrag|rechnungsbetrag|endbetrag|zu\s*zahlender\s*betrag|summe|total(?:\s*amount)?|amount\s*due|(?<!netto[\s\-])betrag)"
_AMOUNT_PATTERN = re.compile(
    rf"{_AMOUNT_LABELS}[^\d\-]{{0,24}}([+-]?\d{{1,3}}(?:[.\s]\d{{3}})*[.,]\d{{2}}|[+-]?\d+[.,]\d{{2}})\s*(EUR|€|USD|\$|GBP|£)?",
    re.IGNORECASE,
)
_FALLBACK_EUR_PATTERN = re.compile(
    r"(\d{1,3}(?:\.\d{3})*,\d{2}|\d+\.\d{2})\s*(?:EUR|€)",
    re.IGNORECASE,
)
_REF_PATTERN = re.compile(
    r"(?:rechnungs(?:nummer|nr\.?)|invoice\s*(?:no\.?|number|#)|bestell(?:nummer|nr\.?)|order\s*(?:no\.?|#))[:\s#]*((?=[A-Z0-9\-/]*\d)[A-Z0-9\-/]{4,32})",
    re.IGNORECASE,
)


def _parse_amount(raw: str) -> float | None:
    cleaned = (
        raw.replace(" ", "").replace("€", "").replace("$", "").replace("£", "").strip()
    )
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = (
            cleaned.replace(".", "").replace(",", ".")
            if cleaned.rfind(",") > cleaned.rfind(".")
            else cleaned.replace(",", "")
        )
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


def detect_payment_method(text: str) -> str:
    """Detect payment method from Paperless OCR/email text."""
    low = text.lower()
    if "paypal" in low:
        return "paypal"
    if any(
        k in low
        for k in (
            "kreditkarte",
            "credit card",
            "visa",
            "mastercard",
            "amex",
            "american express",
        )
    ):
        return "credit_card"
    if any(
        k in low
        for k in (
            "lastschrift",
            "sepa-lastschrift",
            "direct debit",
            "einzugsermächtigung",
        )
    ):
        return "direct_debit"
    if any(
        k in low for k in ("überweisung", "bank transfer", "vorkasse", "iban", "sepa")
    ):
        return "sepa_transfer"
    return "unknown"


def extract_invoice_metadata(
    doc: dict[str, Any], base_url: str
) -> dict[str, Any] | None:
    """Extract structured invoice/order metadata from a Paperless-ngx document dict."""
    doc_id = doc.get("id")
    if doc_id is None:
        return None
    title = str(doc.get("title") or "")
    content = str(doc.get("content") or "")
    correspondent_raw = doc.get("correspondent_name") or doc.get("correspondent")
    correspondent = (
        str(correspondent_raw)
        if correspondent_raw and not isinstance(correspondent_raw, int) and not str(correspondent_raw).isdigit()
        else ""
    )
    combined = f"{title}\n{content}"

    raw_amount: float | None = None
    currency = "EUR"
    match = _AMOUNT_PATTERN.search(combined)
    if match:
        raw_amount = _parse_amount(match.group(1))
        cur_token = (match.group(2) or "EUR").upper()
        currency = {"€": "EUR", "$": "USD", "£": "GBP"}.get(cur_token, cur_token)
    else:
        fb_matches = _FALLBACK_EUR_PATTERN.findall(combined)
        parsed = [_parse_amount(m) for m in fb_matches]
        valid = [p for p in parsed if p is not None and p > 0]
        if valid:
            raw_amount = max(valid)

    if raw_amount is None or raw_amount == 0:
        return None

    is_refund = any(
        k in combined.lower()
        for k in ("gutschrift", "rückerstattung", "refund", "credit note")
    )
    signed_amount = abs(raw_amount) if is_refund else -abs(raw_amount)

    raw_date = str(doc.get("created") or doc.get("added") or "")[:10]
    try:
        doc_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
    except ValueError:
        doc_date = date.today()

    ref_match = _REF_PATTERN.search(combined)
    invoice_ref = ref_match.group(1) if ref_match else ""
    merchant = (
        correspondent
        if correspondent and not correspondent.isdigit()
        else title.split("-")[0].strip()
    )

    return {
        "paperless_doc_id": int(doc_id),
        "paperless_url": f"{base_url.rstrip('/')}/documents/{doc_id}/details",
        "title": title,
        "merchant": merchant[:80] or "Paperless Document",
        "amount": round(signed_amount, 2),
        "currency": currency,
        "date": doc_date.isoformat(),
        "payment_method": detect_payment_method(combined),
        "invoice_ref": invoice_ref,
    }


def _tokens(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9]{3,}", text.lower())
        if t not in ("gmbh", "inc", "ltd", "paypal", "europe", "rechnung")
    }


def _settlement_window(payment_method: str) -> tuple[int, int]:
    """Return (days_before, days_after) tolerance for matching bank/card bookings."""
    if payment_method in ("sepa_transfer", "direct_debit"):
        return (3, 14)
    if payment_method in ("paypal", "credit_card"):
        return (2, 10)
    return (3, 14)


def find_matching_transaction(
    invoice: dict[str, Any],
    transactions: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Find best settled transaction matching `invoice` across PayPal, CC, and delayed SEPA."""
    inv_amount = float(invoice["amount"])
    inv_date = date.fromisoformat(invoice["date"])
    before_days, after_days = _settlement_window(
        invoice.get("payment_method", "unknown")
    )
    min_d = inv_date - timedelta(days=before_days)
    max_d = inv_date + timedelta(days=after_days)
    inv_tokens = _tokens(f"{invoice.get('merchant', '')} {invoice.get('title', '')}")
    inv_ref = str(invoice.get("invoice_ref") or "").lower()

    best_tx: dict[str, Any] | None = None
    best_score = -1.0

    for tx in transactions:
        if str(tx.get("source") or "") == "paperless_pending":
            continue
        tx_amount = float(tx.get("amount") or 0.0)
        if abs(tx_amount - inv_amount) > 0.05:
            continue
        try:
            tx_date = date.fromisoformat(str(tx.get("date") or "")[:10])
        except ValueError:
            continue
        if not (min_d <= tx_date <= max_d):
            continue

        tx_text = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
        score = 10.0 - abs((tx_date - inv_date).days) * 0.2
        if inv_ref and inv_ref in tx_text:
            score += 20.0
        tx_tokens = _tokens(tx_text)
        overlap = len(inv_tokens & tx_tokens)
        score += overlap * 5.0
        if invoice.get("payment_method") == "paypal" and "paypal" in tx_text:
            score += 4.0
        if score > best_score:
            best_score = score
            best_tx = tx

    return best_tx


def reconcile_invoices_with_history(
    invoices: list[dict[str, Any]],
    history_store: Any,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Match Paperless invoices to settled transactions or maintain pending entries without duplicates."""
    existing = history_store.get_all_transactions()
    by_doc_id: dict[int, dict[str, Any]] = {}
    for tx in existing:
        if tx.get("paperless_doc_id") is not None:
            by_doc_id[int(tx["paperless_doc_id"])] = tx

    stats = {
        "analyzed": len(invoices),
        "matched": 0,
        "pending_created": 0,
        "already_linked": 0,
    }
    updates_by_acct: dict[str, list[dict[str, Any]]] = {}

    for inv in invoices:
        doc_id = int(inv["paperless_doc_id"])
        matched = find_matching_transaction(inv, existing)
        if matched:
            if matched.get("paperless_doc_id") == doc_id:
                stats["already_linked"] += 1
                continue
            enriched = dict(matched)
            enriched["paperless_doc_id"] = doc_id
            enriched["paperless_url"] = inv["paperless_url"]
            if inv.get("invoice_ref"):
                enriched["invoice_ref"] = inv["invoice_ref"]
            enriched["payment_method"] = inv["payment_method"]
            acct = str(enriched.get("account_id") or "paperless:matched")
            updates_by_acct.setdefault(acct, []).append(enriched)
            stats["matched"] += 1
            continue

        if doc_id in by_doc_id:
            existing_tx = by_doc_id[doc_id]
            if (
                existing_tx.get("source") == "paperless_pending"
                and (
                    existing_tx.get("amount") != inv["amount"]
                    or existing_tx.get("purpose") != f"[Pending {inv['payment_method']}] {inv['title']} {inv['invoice_ref']}".strip()
                )
            ):
                updated_tx = dict(existing_tx)
                updated_tx["amount"] = inv["amount"]
                updated_tx["date"] = inv["date"]
                updated_tx["applicant_name"] = inv["merchant"]
                updated_tx["purpose"] = f"[Pending {inv['payment_method']}] {inv['title']} {inv['invoice_ref']}".strip()
                updated_tx["payment_method"] = inv["payment_method"]
                updates_by_acct.setdefault("paperless:pending", []).append(updated_tx)
                stats["pending_created"] += 1
                continue
            stats["already_linked"] += 1
            continue

        pending_tx = {
            "id": f"paperless_{doc_id}",
            "account_id": "paperless:pending",
            "date": inv["date"],
            "amount": inv["amount"],
            "currency": inv["currency"],
            "applicant_name": inv["merchant"],
            "purpose": f"[Pending {inv['payment_method']}] {inv['title']} {inv['invoice_ref']}".strip(),
            "source": "paperless_pending",
            "status": "pending",
            "paperless_doc_id": doc_id,
            "paperless_url": inv["paperless_url"],
            "payment_method": inv["payment_method"],
        }
        updates_by_acct.setdefault("paperless:pending", []).append(pending_tx)
        stats["pending_created"] += 1

    if not dry_run:
        for acct, txs in updates_by_acct.items():
            history_store.upsert_transactions(
                acct, txs, source=txs[0].get("source", "paperless")
            )
        if hasattr(history_store, "async_save"):
            # Caller awaits async_save if available
            stats["needs_save"] = True
    return stats


async def async_fetch_paperless_documents(
    base_url: str,
    api_token: str,
    *,
    document_id: int | None = None,
    max_pages: int = 20,
) -> list[dict[str, Any]]:
    """Fetch one or all Paperless-ngx documents asynchronously."""
    headers = {"Authorization": f"Token {api_token}"}
    base = base_url.rstrip("/")
    docs: list[dict[str, Any]] = []
    async with aiohttp.ClientSession(
        headers=headers, timeout=aiohttp.ClientTimeout(total=20)
    ) as session:
        if document_id is not None:
            async with session.get(f"{base}/api/documents/{document_id}/") as resp:
                resp.raise_for_status()
                docs.append(await resp.json())
            return docs

        url: str | None = f"{base}/api/documents/?page_size=100&ordering=-created"
        pages = 0
        while url and pages < max_pages:
            async with session.get(url) as resp:
                resp.raise_for_status()
                data = await resp.json()
            docs.extend(data.get("results", []))
            url = data.get("next")
            pages += 1
    return docs
