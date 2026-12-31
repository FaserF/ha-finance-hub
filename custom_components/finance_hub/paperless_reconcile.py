"""Paperless-ngx matching, reconciliation, and HTTP fetch helpers."""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp


def _tokens(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9]{3,}", text.lower())
        if t not in ("gmbh", "inc", "ltd", "paypal", "europe", "rechnung")
    }


def _settlement_window(payment_method: str) -> tuple[int, int]:
    """Return (days_before, days_after) tolerance for matching bank/card bookings."""
    if payment_method in ("sepa_transfer", "direct_debit", "unknown"):
        return (5, 20)
    return (3, 14)


def find_matching_transaction(
    invoice: dict[str, Any],
    transactions: list[dict[str, Any]],
    *,
    claimed_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    """Find best settled transaction matching `invoice` across FinTS and MoneyManager."""
    inv_amount = float(invoice["amount"])
    inv_date = date.fromisoformat(invoice["date"])
    inv_method = str(invoice.get("payment_method") or "unknown")
    inv_doc_id = int(invoice.get("paperless_doc_id") or -1)
    before_days, after_days = _settlement_window(inv_method)
    min_d = inv_date - timedelta(days=before_days)
    max_d = inv_date + timedelta(days=after_days)
    inv_tokens = _tokens(f"{invoice.get('merchant', '')} {invoice.get('title', '')}")
    inv_ref = str(invoice.get("invoice_ref") or "").lower()
    inv_iban = str(invoice.get("vendor_iban") or "").replace(" ", "").upper()

    best_tx: dict[str, Any] | None = None
    best_score = -1.0

    for tx in transactions:
        src = str(tx.get("source") or "")
        if src == "paperless_pending":
            continue
        tx_id = str(tx.get("id") or "")
        existing_doc = tx.get("paperless_doc_id")
        if existing_doc is not None and int(existing_doc) != inv_doc_id:
            continue
        if claimed_ids and tx_id in claimed_ids and existing_doc != inv_doc_id:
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

        acct_low = str(tx.get("account_id") or "").lower()
        tx_text = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
        tx_compact = re.sub(r"\s+", "", tx_text).upper()
        overlap = len(inv_tokens & _tokens(tx_text))
        has_ref = bool(inv_ref and inv_ref in tx_text)
        has_iban = bool(inv_iban and inv_iban in tx_compact)
        if not (overlap > 0 or has_ref or has_iban):
            continue
        score = 10.0 - abs((tx_date - inv_date).days) * 0.2
        if has_ref:
            score += 25.0
        if has_iban:
            score += 20.0
        score += overlap * 5.0
        if inv_method == "paypal" and ("paypal" in tx_text or "mm:paypal" in acct_low):
            score += 6.0
        elif inv_method == "credit_card" and (
            "visa" in tx_text or "kreditkarte" in acct_low
        ):
            score += 6.0
        elif inv_method == "salary" and any(
            k in tx_text for k in ("gehalt", "lohn", "entgelt")
        ):
            score += 10.0
        if src == "fints":
            score += 2.0
        if score > best_score:
            best_score = score
            best_tx = tx

    return best_tx if best_score >= 12.0 else None


_ENRICHMENT_KEYS = (
    "invoice_ref",
    "payment_method",
    "doc_kind",
    "gross_amount",
    "net_amount",
    "vat_amount",
    "vendor_iban",
    "vendor_tax_id",
    "beleg_ocr_status",
    "gross_salary",
    "net_salary",
    "total_taxes",
    "total_social",
    "tax_class",
    "payroll_month",
    "employer_name",
)


def _apply_enrichment(target: dict[str, Any], inv: dict[str, Any]) -> None:
    """Copy non-empty Paperless accounting/payroll fields onto a transaction dict."""
    target["paperless_doc_id"] = int(inv["paperless_doc_id"])
    target["paperless_url"] = inv["paperless_url"]
    for key in _ENRICHMENT_KEYS:
        if inv.get(key) not in (None, ""):
            target[key] = inv[key]


async def async_reconcile_invoices_with_ai(
    hass: Any,
    ai_entity_id: str | None,
    invoices: list[dict[str, Any]],
    history_store: Any,
    *,
    dry_run: bool = False,
    pending_max_age_days: int = 90,
) -> dict[str, Any]:
    """Reconcile Paperless invoices with optional AI fallback for unmatched close candidates."""
    stats = reconcile_invoices_with_history(
        invoices, history_store, dry_run=dry_run, pending_max_age_days=pending_max_age_days
    )
    if not ai_entity_id or hass is None:
        return stats
    from .ai_insights import async_ai_match_document

    existing = history_store.get_all_transactions()
    by_doc = {int(t["paperless_doc_id"]): t for t in existing if t.get("paperless_doc_id") is not None and t.get("source") != "paperless_pending"}
    claimed_ids = {str(t.get("id") or "") for t in by_doc.values()}
    ai_matched = 0
    updates: dict[str, list[dict[str, Any]]] = {}
    stale_pending: list[str] = []
    for inv in invoices:
        if inv.get("paperless_doc_id") is None:
            continue
        doc_id = int(inv["paperless_doc_id"])
        if doc_id in by_doc:
            continue
        inv_amt = float(inv.get("amount") or 0.0)
        candidates = [
            tx for tx in existing
            if str(tx.get("id") or "") not in claimed_ids
            and str(tx.get("source") or "") != "paperless_pending"
            and abs(float(tx.get("amount") or 0.0) - inv_amt) <= max(2.0, abs(inv_amt) * 0.05)
        ]
        if not candidates:
            continue
        picked = await async_ai_match_document(hass, ai_entity_id, inv, candidates[:8])
        if picked:
            claimed_ids.add(str(picked.get("id") or ""))
            enriched = dict(picked)
            _apply_enrichment(enriched, inv)
            updates.setdefault(str(enriched.get("account_id") or "paperless:matched"), []).append(enriched)
            stale_pending.append(f"paperless_{doc_id}")
            ai_matched += 1
    if not dry_run and updates:
        if hasattr(history_store, "remove_transactions") and stale_pending:
            history_store.remove_transactions(stale_pending)
        for acct, txs in updates.items():
            history_store.upsert_transactions(acct, txs, source="paperless")
        stats["needs_save"] = True
    stats["ai_matched"] = ai_matched
    stats["matched"] = int(stats.get("matched") or 0) + ai_matched
    return stats


def reconcile_invoices_with_history(
    invoices: list[dict[str, Any]],
    history_store: Any,
    *,
    dry_run: bool = False,
    pending_max_age_days: int = 90,
) -> dict[str, Any]:
    """Match Paperless invoices/payslips to settled transactions or maintain pending entries."""
    existing = history_store.get_all_transactions()
    by_doc_id: dict[int, dict[str, Any]] = {}
    pending_ids_by_doc: dict[int, str] = {}
    for tx in existing:
        if str(tx.get("source") or "") == "paperless_pending" and str(
            tx.get("id") or ""
        ).startswith("paperless_"):
            try:
                pending_ids_by_doc[int(str(tx["id"]).split("_", 1)[1])] = str(tx["id"])
            except ValueError as _exc:
                logging.getLogger(__name__).debug(
                    "Ignored exception in paperless_reconcile.py: %s", _exc
                )
        if tx.get("paperless_doc_id") is not None:
            by_doc_id[int(tx["paperless_doc_id"])] = tx

    stats: dict[str, Any] = {
        "analyzed": len(invoices),
        "matched": 0,
        "pending_created": 0,
        "already_linked": 0,
        "stale_removed": 0,
    }
    updates_by_acct: dict[str, list[dict[str, Any]]] = {}
    stale_pending_ids: set[str] = set()
    claimed_tx_ids: set[str] = {
        str(t.get("id") or "")
        for t in existing
        if t.get("paperless_doc_id") is not None
        and str(t.get("source") or "") != "paperless_pending"
    }
    orphan_pending = [
        t
        for t in existing
        if str(t.get("source") or "") == "paperless_pending"
        and t.get("paperless_doc_id") is None
    ]
    from .paperless_sync import _NON_TX_DOC_TYPES

    for tx in existing:
        if str(tx.get("source") or "") == "paperless_pending" and tx.get("id"):
            hay = f"{tx.get('purpose') or ''} {tx.get('applicant_name') or ''}".lower()
            if any(k in hay for k in _NON_TX_DOC_TYPES):
                stale_pending_ids.add(str(tx["id"]))

    for inv in invoices:
        if inv.get("paperless_doc_id") is None:
            continue
        doc_id = int(inv["paperless_doc_id"])
        matched = find_matching_transaction(inv, existing, claimed_ids=claimed_tx_ids)
        if matched:
            claimed_tx_ids.add(str(matched.get("id") or ""))
            if doc_id in pending_ids_by_doc:
                stale_pending_ids.add(pending_ids_by_doc[doc_id])
            inv_toks = _tokens(f"{inv.get('merchant', '')} {inv.get('title', '')}")
            for op in orphan_pending:
                if abs(float(op.get("amount") or 0.0) - float(inv["amount"])) <= 0.05:
                    op_toks = _tokens(
                        f"{op.get('applicant_name', '')} {op.get('purpose', '')}"
                    )
                    if inv_toks & op_toks:
                        stale_pending_ids.add(str(op["id"]))
            enriched = dict(matched)
            _apply_enrichment(enriched, inv)
            if matched == enriched:
                stats["already_linked"] += 1
                continue
            acct = str(enriched.get("account_id") or "paperless:matched")
            updates_by_acct.setdefault(acct, []).append(enriched)
            stats["matched"] += 1
            continue

        if doc_id in by_doc_id:
            existing_tx = by_doc_id[doc_id]
            new_purpose = f"[Pending {inv['payment_method']}] {inv['title']} {inv.get('invoice_ref', '')}".strip()
            candidate = dict(existing_tx)
            _apply_enrichment(candidate, inv)
            candidate["amount"] = inv["amount"]
            candidate["date"] = inv["date"]
            candidate["applicant_name"] = inv["merchant"]
            candidate["purpose"] = new_purpose
            if (
                existing_tx.get("source") == "paperless_pending"
                and candidate != existing_tx
            ):
                updates_by_acct.setdefault("paperless:pending", []).append(candidate)
                stats["pending_created"] += 1
                continue
            stats["already_linked"] += 1
            continue

        try:
            inv_age = (date.today() - date.fromisoformat(str(inv["date"])[:10])).days
        except ValueError:
            inv_age = pending_max_age_days + 1
        if pending_max_age_days > 0 and inv_age > pending_max_age_days:
            continue

        pending_tx: dict[str, Any] = {
            "id": f"paperless_{doc_id}",
            "account_id": "paperless:pending",
            "date": inv["date"],
            "amount": inv["amount"],
            "currency": inv["currency"],
            "applicant_name": inv["merchant"],
            "purpose": f"[Pending {inv['payment_method']}] {inv['title']} {inv.get('invoice_ref', '')}".strip(),
            "source": "paperless_pending",
            "status": "pending",
        }
        _apply_enrichment(pending_tx, inv)
        updates_by_acct.setdefault("paperless:pending", []).append(pending_tx)
        stats["pending_created"] += 1

    if not dry_run:
        if stale_pending_ids and hasattr(history_store, "remove_transactions"):
            stats["stale_removed"] = history_store.remove_transactions(
                sorted(stale_pending_ids)
            )
            stats["needs_save"] = True
        for acct, txs in updates_by_acct.items():
            history_store.upsert_transactions(
                acct, txs, source=txs[0].get("source", "paperless")
            )
        if updates_by_acct and hasattr(history_store, "async_save"):
            stats["needs_save"] = True
    return stats


async def async_fetch_lookup_maps(
    base_url: str,
    api_token: str,
    *,
    hass: Any = None,
) -> dict[str, dict[int, str]]:
    """Fetch Paperless-ngx ID -> name maps for custom_fields, correspondents, document_types, tags."""
    headers = {"Authorization": f"Token {api_token}"}
    base = base_url.rstrip("/")
    maps: dict[str, dict[int, str]] = {}
    timeout = aiohttp.ClientTimeout(total=20)
    shared_session = None
    if hass is not None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        shared_session = async_get_clientsession(hass)

    async def _fetch_all(session: aiohttp.ClientSession) -> None:
        for ep in ("custom_fields", "correspondents", "document_types", "tags"):
            m: dict[int, str] = {}
            url: str | None = f"{base}/api/{ep}/?page_size=200"
            while url:
                async with session.get(url, headers=headers, timeout=timeout) as resp:
                    if resp.status >= 400:
                        break
                    data = await resp.json()
                for item in data.get("results", []):
                    if item.get("id") is not None and item.get("name"):
                        m[int(item["id"])] = str(item["name"])
                url = _normalize_next_url(base, data.get("next"))
            maps[ep] = m

    if shared_session is not None:
        await _fetch_all(shared_session)
    else:
        async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
            await _fetch_all(session)
    return maps


def resolve_document_lookups(
    doc: dict[str, Any], maps: dict[str, dict[int, str]]
) -> dict[str, Any]:
    """Attach resolved *_name fields onto a copy of a Paperless document dict."""
    out = dict(doc)
    corr = doc.get("correspondent")
    if isinstance(corr, int) and corr in maps.get("correspondents", {}):
        out["correspondent_name"] = maps["correspondents"][corr]
    dtype = doc.get("document_type")
    if isinstance(dtype, int) and dtype in maps.get("document_types", {}):
        out["document_type_name"] = maps["document_types"][dtype]
    tag_map = maps.get("tags", {})
    raw_tags = doc.get("tags") or []
    if raw_tags and tag_map:
        out["tags_names"] = [
            tag_map[int(t)]
            for t in raw_tags
            if isinstance(t, int) and int(t) in tag_map
        ]
    return out


def _normalize_next_url(base: str, next_url: str | None) -> str | None:
    """Keep Paperless pagination on the configured scheme/host to preserve Authorization."""
    if not next_url:
        return None
    base_parts = urlsplit(base)
    next_parts = urlsplit(next_url)
    if not next_parts.netloc:
        return urlunsplit(
            (
                base_parts.scheme,
                base_parts.netloc,
                next_parts.path,
                next_parts.query,
                "",
            )
        )
    if (next_parts.hostname or "").lower() != (base_parts.hostname or "").lower():
        return None
    return urlunsplit(
        (
            base_parts.scheme,
            base_parts.netloc,
            next_parts.path,
            next_parts.query,
            "",
        )
    )


async def async_fetch_paperless_documents(
    base_url: str,
    api_token: str,
    *,
    document_id: int | None = None,
    max_pages: int = 20,
    hass: Any = None,
) -> list[dict[str, Any]]:
    """Fetch one or all Paperless-ngx documents asynchronously."""
    headers = {"Authorization": f"Token {api_token}"}
    base = base_url.rstrip("/")
    docs: list[dict[str, Any]] = []
    timeout = aiohttp.ClientTimeout(total=20)
    shared_session = None
    if hass is not None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        shared_session = async_get_clientsession(hass)

    async def _fetch_docs(session: aiohttp.ClientSession) -> None:
        if document_id is not None:
            async with session.get(
                f"{base}/api/documents/{document_id}/", headers=headers, timeout=timeout
            ) as resp:
                resp.raise_for_status()
                docs.append(await resp.json())
            return

        url: str | None = f"{base}/api/documents/?page_size=100&ordering=-created"
        pages = 0
        while url and pages < max_pages:
            async with session.get(url, headers=headers, timeout=timeout) as resp:
                resp.raise_for_status()
                data = await resp.json()
            docs.extend(data.get("results", []))
            url = _normalize_next_url(base, data.get("next"))
            pages += 1

    if shared_session is not None:
        await _fetch_docs(shared_session)
    else:
        async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
            await _fetch_docs(session)
    return docs
