"""Transaction categorization rules, transfer detection, and enrichment helpers."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .smart_recurring import (
    detect_smart_subscriptions,
    infer_merchant_categories,
    normalize_merchant_key,
)


def _merge_rule_dict(
    base_internal: list[str],
    base_cats: dict[str, list[str]],
    base_mm: dict[str, str],
    override: dict[str, Any],
) -> None:
    for kw in override.get("internal_keywords") or []:
        low = str(kw).lower().strip()
        if low and low not in base_internal:
            base_internal.append(low)
    for k, v in (override.get("mm_category_map") or {}).items():
        low_k = str(k).lower().strip()
        if low_k and v:
            base_mm[low_k] = str(v)
    for cat, kws in (override.get("categories") or {}).items():
        cat_name = str(cat).strip()
        if not cat_name:
            continue
        existing = base_cats.setdefault(cat_name, [])
        for kw in kws or []:
            low_kw = str(kw).lower().strip()
            if low_kw and low_kw not in existing:
                existing.append(low_kw)


def _load_universal_rules() -> tuple[
    tuple[str, ...], list[tuple[str, tuple[str, ...]]], dict[str, str]
]:
    rules_path = Path(__file__).parent / "data" / "category_rules.json"
    raw = json.loads(rules_path.read_text(encoding="utf-8"))
    internal_list: list[str] = [
        str(k).lower().strip()
        for k in raw.get("internal_keywords", [])
        if str(k).strip()
    ]
    cats_map: dict[str, list[str]] = {
        str(cat): [str(k).lower().strip() for k in kws if str(k).strip()]
        for cat, kws in (raw.get("categories") or {}).items()
    }
    mm_map: dict[str, str] = {
        str(k).lower(): str(v) for k, v in (raw.get("mm_category_map") or {}).items()
    }
    custom_path = Path(
        os.environ.get("FINANCE_HUB_CATEGORY_RULES_PATH")
        or "/config/finance_hub_category_rules.json"
    )
    if custom_path.is_file():
        try:
            custom_raw = json.loads(custom_path.read_text(encoding="utf-8"))
            if isinstance(custom_raw, dict):
                _merge_rule_dict(internal_list, cats_map, mm_map, custom_raw)
        except (OSError, ValueError) as _exc:
            logging.getLogger(__name__).debug(
                "Ignored exception in analytics_rules.py: %s", _exc
            )
    cats = [(cat, tuple(kws)) for cat, kws in cats_map.items()]
    return tuple(internal_list), cats, mm_map


INTERNAL_TRANSFER_KEYWORDS, DEFAULT_CATEGORY_RULES, _MM_CATEGORY_MAP = (
    _load_universal_rules()
)


def is_internal_transfer(
    tx: dict[str, Any],
    own_ibans: set[str],
    own_names: set[str] | None = None,
) -> bool:
    """Return True if a transaction is an internal transfer between own accounts or brokers."""
    haystack = (
        (
            f"{tx.get('purpose', '')} {tx.get('applicant_name', '')} "
            f"{tx.get('category', '')} {tx.get('detail', '')}"
        )
        .lower()
        .strip()
    )
    compact = haystack.replace(" ", "").upper()
    tx_account = str(tx.get("account_id") or "").replace(" ", "").upper()

    for iban in own_ibans:
        clean_iban = iban.replace(" ", "").upper()
        if clean_iban and clean_iban != tx_account and clean_iban in compact:
            return True

    applicant_norm = " ".join(str(tx.get("applicant_name") or "").lower().split())
    if applicant_norm and own_names:
        applicant_tokens = {
            tok for tok in re.findall(r"[a-z0-9äöüß]+", applicant_norm) if len(tok) >= 2
        }
        for owner in own_names:
            owner_norm = " ".join(owner.lower().split())
            if not owner_norm:
                continue
            if applicant_norm == owner_norm or owner_norm in applicant_norm:
                return True
            owner_tokens = {
                tok for tok in re.findall(r"[a-z0-9äöüß]+", owner_norm) if len(tok) >= 2
            }
            if len(owner_tokens) >= 2 and owner_tokens.issubset(applicant_tokens):
                return True

    return any(kw in haystack for kw in INTERNAL_TRANSFER_KEYWORDS)


_MAX_RULE_PATTERN_LEN = 128
_UNSAFE_REGEX_RE = re.compile(r"\([^)]*[+*][^)]*\)[+*{]|(\.\*){2,}")


def _rule_matches(pattern: str, haystack: str) -> bool:
    """Safely match a user category rule against transaction text without ReDoS."""
    if not pattern or len(pattern) > _MAX_RULE_PATTERN_LEN:
        return False
    if _UNSAFE_REGEX_RE.search(pattern):
        return pattern in haystack
    try:
        return bool(re.search(pattern, haystack))
    except re.error:
        return pattern in haystack


def categorize_transaction(
    tx: dict[str, Any],
    custom_rules: list[dict[str, str]] | None = None,
) -> str:
    """Assign a category to a transaction using custom rules first, then defaults."""
    if str(tx.get("source") or "").strip().lower() == "manual":
        explicit_cat = str(tx.get("mm_category") or tx.get("category") or "").strip()
        if explicit_cat:
            return _MM_CATEGORY_MAP.get(explicit_cat.lower(), explicit_cat)

    haystack = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower().strip()

    for rule in custom_rules or []:
        pattern = str(rule.get("pattern") or "").strip().lower()
        category = str(rule.get("category") or "").strip()
        if not pattern or not category:
            continue
        if _rule_matches(pattern, haystack):
            return category

    for category, keywords in DEFAULT_CATEGORY_RULES:
        if any(kw in haystack for kw in keywords):
            return category

    mm_cat = str(tx.get("mm_category") or tx.get("category") or "").strip()
    if mm_cat:
        return _MM_CATEGORY_MAP.get(mm_cat.lower(), mm_cat)

    amount = float(tx.get("amount") or 0.0)
    return "Other Income" if amount > 0 else "Other"


_VISA_MERCHANT_RE = re.compile(r"^visa\s+(.+?)(?:\s+nr\s+xxxx|\s+dekaufumsatz|$)", re.I)
_DIVIDEND_ISIN_RE = re.compile(r"zins/dividende\s*isin\s+[a-z0-9]{12}\s+(.+)", re.I)
_GLUED_IBAN_RE = re.compile(r"^(?:DE\d{20}|[A-Z]{2}\d{2}\d{10,24})\s*")


def extract_counterparty_fallback(tx: dict[str, Any]) -> str:
    """Derive a clean, readable counterparty (preferring enriched display_name)."""
    disp = str(tx.get("display_name") or "").strip()
    if disp:
        return disp
    existing = _GLUED_IBAN_RE.sub(
        "", str(tx.get("applicant_name") or "").strip()
    ).strip()
    if existing:
        if m := _VISA_MERCHANT_RE.search(existing):
            return m.group(1).strip()[:40]
        return existing
    purpose = " ".join(str(tx.get("purpose") or "").split())
    if not purpose:
        return ""
    low = purpose.lower()
    if "wp.abrechnung" in low or "wertpapierabrechnung" in low:
        return "Wertpapierabrechnung"
    if m := _DIVIDEND_ISIN_RE.search(purpose):
        return m.group(1).strip()[:40]
    if m := _VISA_MERCHANT_RE.search(purpose):
        return m.group(1).strip()[:40]
    return purpose[:36]


def extract_payment_method(tx: dict[str, Any]) -> str:
    """Derive unified Zahlungsmittel / payment_method across FinTS, PSD2, PayPal, and MoneyManager."""
    explicit = str(tx.get("payment_method") or "").strip()
    if explicit:
        return explicit
    acc_id = str(tx.get("account_id") or "").strip()
    if acc_id.lower().startswith("mm:"):
        mm_acc = acc_id[3:].strip()
        if mm_acc.lower() == "barzahlung":
            return "Bargeld"
        if mm_acc:
            return mm_acc
    acc_id = str(tx.get("account_id") or "")
    if acc_id.lower().startswith("mm:"):
        return acc_id[3:].strip() or "Bargeld"
    txt = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')} {tx.get('bank_name', '')} {acc_id}".lower()
    if "paypal" in txt or "pp." in txt:
        return "PayPal"
    if "gpay" in txt or "google pay" in txt:
        return "GPay"
    if "visa" in txt or "mastercard" in txt or "kreditkarte" in txt:
        return "Kreditkarte"
    if "lastschrift" in txt:
        return "SEPA Lastschrift"
    return "Bankkonto"


def _find_matched_transfer_ids(transactions: list[dict[str, Any]]) -> set[str]:
    """Detect paired opposite-amount transfers between different own accounts within 3 days."""
    matched: set[str] = set()
    parsed: list[tuple[str, str, float, datetime, str]] = []
    for tx in transactions:
        src = str(tx.get("source") or "").lower()
        if src == "paperless_pending":
            continue
        tx_id = str(tx.get("id") or "")
        acc_id = str(tx.get("account_id") or "")
        amt = round(float(tx.get("amount") or 0.0), 2)
        if not tx_id or amt == 0.0:
            continue
        try:
            dt = datetime.strptime(str(tx.get("date") or "")[:10], "%Y-%m-%d")
        except ValueError:
            continue
        parsed.append((tx_id, acc_id, amt, dt, src))

    pos_by_amt: dict[float, list[tuple[int, str, str, datetime, str]]] = {}
    for j, (id_b, acc_b, amt_b, dt_b, src_b) in enumerate(parsed):
        if amt_b > 0:
            pos_by_amt.setdefault(amt_b, []).append((j, id_b, acc_b, dt_b, src_b))

    used: set[str] = set()
    for i, (id_a, acc_a, amt_a, dt_a, src_a) in enumerate(parsed):
        if id_a in used or amt_a >= 0:
            continue
        candidates = pos_by_amt.get(round(-amt_a, 2))
        if not candidates:
            continue
        for j, id_b, acc_b, dt_b, src_b in candidates:
            if j == i or id_b in used or acc_a == acc_b:
                continue
            if src_a == "moneymanager" and src_b == "moneymanager":
                continue
            if abs((dt_a - dt_b).days) <= 3:
                matched.add(id_a)
                matched.add(id_b)
                used.add(id_a)
                used.add(id_b)
                break
    return matched


def enrich_transactions(
    transactions: list[dict[str, Any]],
    *,
    own_ibans: set[str],
    own_names: set[str] | None = None,
    custom_rules: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Attach computed applicant_name fallback, learned category, and is_internal to transactions."""
    matched_ids = _find_matched_transfer_ids(transactions)
    learned = infer_merchant_categories(
        transactions, lambda t: categorize_transaction(t, custom_rules)
    )
    out: list[dict[str, Any]] = []
    for tx in transactions:
        internal = (
            bool(tx.get("is_internal"))
            or str(tx.get("id") or "") in matched_ids
            or is_internal_transfer(tx, own_ibans, own_names)
        )
        applicant = extract_counterparty_fallback(tx)
        category = "Internal" if internal else categorize_transaction(tx, custom_rules)
        if not internal and category in ("Other", "Other Income"):
            learned_cat = learned.get(normalize_merchant_key(tx))
            if learned_cat:
                category = learned_cat
        out.append(
            {
                **tx,
                "applicant_name": applicant,
                "category": category,
                "is_internal": internal,
                "payment_method": extract_payment_method(tx),
            }
        )
    return out


def is_zero_temp_hold(tx: dict[str, Any]) -> bool:
    """Return True for 0.00 EUR temporary card pre-authorizations/holds."""
    if abs(float(tx.get("amount") or 0.0)) >= 0.005:
        return False
    text = f"{tx.get('applicant_name') or ''} {tx.get('purpose') or ''}".lower()
    return any(
        tok in text
        for tok in ("temp", "temporary hold", "authorization", "vormerkung")
    )


def pick_last_transaction(tx_list: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the most recent non-temp-hold transaction, falling back to tx_list[0]."""
    if not tx_list:
        return None
    for tx in tx_list:
        if isinstance(tx, dict) and not is_zero_temp_hold(tx):
            return tx
    return tx_list[0]


def detect_subscriptions(
    transactions: list[dict[str, Any]],
    own_ibans: set[str],
    *,
    amortize_annual: bool = False,
) -> list[dict[str, Any]]:
    """Detect recurring debit subscriptions across cadences and flag price hikes."""
    return detect_smart_subscriptions(
        transactions,
        own_ibans,
        is_internal_fn=is_internal_transfer,
        categorize_fn=categorize_transaction,
        amortize_annual=amortize_annual,
    )
