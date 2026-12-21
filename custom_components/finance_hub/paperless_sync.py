"""Paperless-ngx document ingestion and hybrid transaction reconciliation for Finance Hub."""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

_AMOUNT_LABELS = r"(?<!netto[\s\-])\b(?:gesamtbetrag|rechnungsbetrag|endbetrag|zu\s*zahlender\s*betrag|summe|total(?:\s*amount)?|amount\s*due|betrag)\b"
_AMOUNT_PATTERN = re.compile(
    rf"{_AMOUNT_LABELS}[^\d\-]{{0,45}}([+-]?\d{{1,3}}(?:[.\s]\d{{3}})*[.,]\d{{2}}|[+-]?\d+[.,]\d{{2}})(?!\.\d{{2,4}})\s*(EUR|€|USD|\$|GBP|£)?",
    re.IGNORECASE,
)
_FALLBACK_EUR_PATTERN = re.compile(
    r"(\d{1,3}(?:\.\d{3})*,\d{2}|\d+\.\d{2})\s*(?:EUR|€)",
    re.IGNORECASE,
)
_REF_PATTERN = re.compile(
    r"(?:rechnungs[\s\-]?(?:nummer|nr\.?)|invoice\s*(?:no\.?|number|#)|bestell[\s\-]?(?:nummer|nr\.?)|order\s*(?:no\.?|#))[:\s#]*((?=[A-Z0-9\-/]*\d)[A-Z0-9\-/]{4,32})",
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


def _parse_monetary(raw: Any) -> tuple[float | None, str | None]:
    """Parse Paperless monetary custom field (e.g. 'EUR12.34' or '12.34 EUR')."""
    if raw is None:
        return None, None
    text = str(raw).strip()
    if not text:
        return None, None
    cur_match = re.match(r"^([A-Z]{3})\s*([+-]?[\d.,]+)$", text, re.IGNORECASE)
    if cur_match:
        return _parse_amount(cur_match.group(2)), cur_match.group(1).upper()
    return _parse_amount(text), None


def _extract_custom_field_map(
    doc: dict[str, Any], field_defs: dict[int, str] | None
) -> dict[str, Any]:
    """Map Paperless doc['custom_fields'] list into {field_name_lower: value}."""
    out: dict[str, Any] = {}
    defs = field_defs or {}
    for entry in doc.get("custom_fields") or []:
        if not isinstance(entry, dict):
            continue
        fid = entry.get("field")
        name = entry.get("field_name") or (
            defs.get(int(fid)) if fid is not None else None
        )
        if name:
            out[str(name).strip().lower()] = entry.get("value")
    return out


def _is_lohnabrechnung(doc: dict[str, Any], cf: dict[str, Any], combined: str) -> bool:
    doc_type = str(doc.get("document_type_name") or "").lower()
    if any(
        k in doc_type
        for k in ("lohnabrechnung", "entgeltabrechnung", "payslip", "gehalt")
    ):
        return True
    tags = [str(t).lower() for t in (doc.get("tags_names") or doc.get("tags") or [])]
    if any("lohnabrechnung" in t for t in tags):
        return True
    low = combined.lower()
    return any(
        k in low
        for k in (
            "lohnabrechnung",
            "gehaltsabrechnung",
            "entgeltabrechnung",
            "nettoauszahlung",
        )
    )


_NON_TX_DOC_TYPES = (
    "kontoauszug",
    "bank statement",
    "steuerbescheid",
    "lohnsteuerbescheinigung",
    "jahressteuerbescheinigung",
    "vertrag",
    "zeugnis",
    "zertifikat",
    "antrag",
    "lieferschein",
)


def _is_non_tx_doc(doc: dict[str, Any], combined: str) -> bool:
    doc_type = str(doc.get("document_type_name") or "").lower()
    if any(k in doc_type for k in _NON_TX_DOC_TYPES):
        return True
    tags = [str(t).lower() for t in (doc.get("tags_names") or doc.get("tags") or [])]
    if any("kontoauszug" in t for t in tags):
        return True
    title_low = str(doc.get("title") or "").lower()
    return any(
        k in title_low
        for k in (
            "kontoauszug",
            "lohnsteuerbescheinigung",
            "jahressteuerbescheinigung",
            "steuerbescheid",
        )
    )


def _is_kontoauszug(doc: dict[str, Any], combined: str) -> bool:
    return _is_non_tx_doc(doc, combined)


def _extract_payroll_note_details(doc: dict[str, Any]) -> dict[str, Any]:
    """Extract tax/social/tax_class/payroll_month from beleg-ocr notes or content."""
    notes_text = "\n".join(
        str(n.get("note") or "")
        for n in (doc.get("notes") or [])
        if isinstance(n, dict)
    )
    text = f"{notes_text}\n{doc.get('content') or ''}"
    details: dict[str, Any] = {}
    for key, pat in (
        (
            "total_taxes",
            r"(?:steuern|lohnsteuer\s*gesamt|total_taxes)[:\s]*([+-]?\d+[.,]\d{2})",
        ),
        (
            "total_social",
            r"(?:sozialabgaben|sv-beiträge|total_social)[:\s]*([+-]?\d+[.,]\d{2})",
        ),
    ):
        m = re.search(pat, text, re.IGNORECASE)
        if m and (val := _parse_amount(m.group(1))) is not None:
            details[key] = abs(val)
    tc = re.search(
        r"(?:steuerklasse|tax\s*class)[:\s]*([I1-6]{1,3}(?:/[I1-6])?)",
        text,
        re.IGNORECASE,
    )
    if tc:
        details["tax_class"] = tc.group(1)
    pm = re.search(
        r"(?:abrechnungsmonat|payroll\s*month|monat)[:\s]*(\d{2}\.\d{4}|\d{4}-\d{2})",
        text,
        re.IGNORECASE,
    )
    if pm:
        details["payroll_month"] = pm.group(1)
    return details


def extract_invoice_metadata(
    doc: dict[str, Any],
    base_url: str,
    *,
    custom_fields: dict[int, str] | None = None,
) -> dict[str, Any] | None:
    """Extract structured invoice, receipt, or payroll metadata from a Paperless-ngx document."""
    doc_id = doc.get("id")
    if doc_id is None:
        return None
    title = str(doc.get("title") or "")
    content = str(doc.get("content") or "")
    correspondent_raw = doc.get("correspondent_name") or doc.get("correspondent")
    correspondent = (
        str(correspondent_raw)
        if correspondent_raw
        and not isinstance(correspondent_raw, int)
        and not str(correspondent_raw).isdigit()
        else ""
    )
    combined = f"{title}\n{content}"
    if _is_kontoauszug(doc, combined):
        return None

    cf = _extract_custom_field_map(doc, custom_fields)
    is_salary = _is_lohnabrechnung(doc, cf, combined)

    gross_cf, gross_cur = _parse_monetary(
        cf.get("bruttobetrag") or cf.get("gross amount")
    )
    net_cf, net_cur = _parse_monetary(cf.get("nettobetrag") or cf.get("net amount"))
    vat_cf, _ = _parse_monetary(cf.get("mwst-betrag") or cf.get("vat amount"))

    raw_amount: float | None = net_cf if is_salary else gross_cf
    currency = (net_cur if is_salary else gross_cur) or "EUR"

    if raw_amount is None:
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

    is_refund = is_salary or any(
        k in combined.lower()
        for k in ("gutschrift", "rückerstattung", "refund", "credit note")
    )
    signed_amount = abs(raw_amount) if is_refund else -abs(raw_amount)

    raw_date = str(doc.get("created") or doc.get("added") or "")[:10]
    try:
        doc_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
    except ValueError:
        doc_date = date.today()

    ref_cf = str(cf.get("rechnungsnummer") or cf.get("invoice number") or "").strip()
    ref_match = _REF_PATTERN.search(combined)
    invoice_ref = ref_cf or (ref_match.group(1) if ref_match else "")
    merchant = (
        correspondent
        if correspondent and not correspondent.isdigit()
        else title.split("-")[0].strip()
    )

    out: dict[str, Any] = {
        "paperless_doc_id": int(doc_id),
        "paperless_url": f"{base_url.rstrip('/')}/documents/{doc_id}/details",
        "title": title,
        "merchant": merchant[:80] or "Paperless Document",
        "amount": round(signed_amount, 2),
        "currency": currency,
        "date": doc_date.isoformat(),
        "payment_method": "salary" if is_salary else detect_payment_method(combined),
        "invoice_ref": invoice_ref,
        "doc_kind": "lohnabrechnung" if is_salary else "invoice",
    }
    if gross_cf is not None:
        out["gross_amount"] = round(abs(gross_cf), 2)
    if net_cf is not None:
        out["net_amount"] = round(abs(net_cf), 2)
    if vat_cf is not None:
        out["vat_amount"] = round(abs(vat_cf), 2)
    if cf.get("iban"):
        out["vendor_iban"] = str(cf["iban"]).strip().replace(" ", "").upper()
    if cf.get("ust-idnr.") or cf.get("vat id"):
        out["vendor_tax_id"] = str(cf.get("ust-idnr.") or cf.get("vat id")).strip()
    if cf.get("beleg-ocr status"):
        out["beleg_ocr_status"] = str(cf["beleg-ocr status"]).strip()
    if is_salary:
        if gross_cf is not None:
            out["gross_salary"] = round(abs(gross_cf), 2)
        out["net_salary"] = round(abs(raw_amount), 2)
        out["employer_name"] = out["merchant"]
        out.update(_extract_payroll_note_details(doc))
    return out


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
            except ValueError:
                pass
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

    for inv in invoices:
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
) -> dict[str, dict[int, str]]:
    """Fetch Paperless-ngx ID -> name maps for custom_fields, correspondents, document_types, tags."""
    headers = {"Authorization": f"Token {api_token}"}
    base = base_url.rstrip("/")
    maps: dict[str, dict[int, str]] = {}
    async with aiohttp.ClientSession(
        headers=headers, timeout=aiohttp.ClientTimeout(total=20)
    ) as session:
        for ep in ("custom_fields", "correspondents", "document_types", "tags"):
            m: dict[int, str] = {}
            url: str | None = f"{base}/api/{ep}/?page_size=200"
            while url:
                async with session.get(url) as resp:
                    if resp.status >= 400:
                        break
                    data = await resp.json()
                for item in data.get("results", []):
                    if item.get("id") is not None and item.get("name"):
                        m[int(item["id"])] = str(item["name"])
                url = data.get("next")
            maps[ep] = m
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
