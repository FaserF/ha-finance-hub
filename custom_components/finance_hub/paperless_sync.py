"""Paperless-ngx document ingestion and hybrid transaction reconciliation for Finance Hub."""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Any

from .paperless_reconcile import (
    _ENRICHMENT_KEYS,
    _apply_enrichment,
    _settlement_window,
    _tokens,
    async_fetch_lookup_maps,
    async_fetch_paperless_documents,
    async_reconcile_invoices_with_ai,
    find_matching_transaction,
    reconcile_invoices_with_history,
    resolve_document_lookups,
)

__all__ = [
    "_ENRICHMENT_KEYS",
    "_apply_enrichment",
    "_settlement_window",
    "_tokens",
    "async_fetch_lookup_maps",
    "async_fetch_paperless_documents",
    "async_reconcile_invoices_with_ai",
    "detect_payment_method",
    "extract_invoice_metadata",
    "find_matching_transaction",
    "reconcile_invoices_with_history",
    "resolve_document_lookups",
]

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
    "finanzamtsbescheinigung",
    "beitragsbescheinigung",
    "steuerbescheinigung",
    "bescheinigung",
    "erträgnisaufstellung",
    "bestätigung beitragszahlung",
    "beitragsdynamik",
    "versicherungsschein",
    "versicherungsurkunde",
    "startunterlagen",
    "beglaubigung",
    "beschluss",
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
    return any(k in title_low for k in _NON_TX_DOC_TYPES)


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
