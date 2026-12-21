"""Dynamic cross-source deduplication & field-merge engine."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

SOURCE_PRIORITY: dict[str, int] = {
    "native_traderepublic": 1,
    "native_trading212": 1,
    "native_alpaca": 1,
    "traderepublic": 1,
    "trading212": 1,
    "alpaca": 1,
    "fints": 2,
    "enable_banking": 3,
    "psd2": 3,
    "psd2_fallback": 3,
    "native_finanzfluss": 4,
    "finanzfluss": 4,
    "manual": 5,
    "native_moneymanager": 6,
    "moneymanager": 6,
}

_INSTITUTION_ALIASES: tuple[tuple[str, str], ...] = (
    ("traderepublic", "traderepublic"),
    ("trade republic", "traderepublic"),
    ("trading212", "trading212"),
    ("trading 212", "trading212"),
    ("alpaca", "alpaca"),
    ("ing-diba", "ing"),
    ("ing diba", "ing"),
    ("ing ", "ing"),
    ("direkt-depot", "ing"),
    ("direktdepot", "ing"),
    ("revolut", "revolut"),
    ("dkb", "dkb"),
    ("c24", "c24"),
    ("n26", "n26"),
    ("comdirect", "comdirect"),
    ("consors", "consorsbank"),
    ("sparkasse", "sparkasse"),
    ("volksbank", "volksbank"),
    ("deutsche bank", "deutsche_bank"),
    ("commerzbank", "commerzbank"),
    ("postbank", "postbank"),
    ("scalable", "scalable"),
)


_CANONICAL_INSTITUTION_NAMES: dict[str, str] = {
    "ing": "ING",
    "traderepublic": "Trade Republic",
    "trading212": "Trading 212",
    "revolut": "Revolut",
    "paypal": "PayPal",
    "alpaca": "Alpaca",
    "dkb": "DKB",
    "c24": "C24",
    "n26": "N26",
    "comdirect": "comdirect",
    "consorsbank": "Consorsbank",
    "sparkasse": "Sparkasse",
    "volksbank": "Volksbank",
    "deutsche_bank": "Deutsche Bank",
    "commerzbank": "Commerzbank",
    "postbank": "Postbank",
    "scalable": "Scalable Capital",
    "finanzfluss": "Finanzfluss",
    "moneymanager": "MoneyManager",
}


def normalize_institution_slug(name: str) -> str:
    """Map bank/broker display names to canonical lowercase slugs."""
    low = (name or "").strip().lower()
    if not low:
        return "unknown"
    for needle, slug in _INSTITUTION_ALIASES:
        if low == needle.strip() or needle in low:
            return slug
    cleaned = re.sub(r"[^a-z0-9]+", "_", low).strip("_")
    return cleaned or "unknown"


def canonical_institution_name(name: str) -> str:
    """Return a clean, unified display name for known banks and brokers."""
    raw = str(name or "").strip()
    if not raw:
        return "Bank"
    slug = normalize_institution_slug(raw)
    return _CANONICAL_INSTITUTION_NAMES.get(slug, raw)


def _normalize_iban(iban: str | None) -> str:
    return re.sub(r"\s+", "", str(iban or "")).upper()


def _priority_of(record: dict[str, Any]) -> int:
    provider = str(
        record.get("provider") or record.get("connection_type") or "manual"
    ).lower()
    return SOURCE_PRIORITY.get(provider, 5)


def _is_healthy(record: dict[str, Any]) -> bool:
    if record.get("online") is False or record.get("stale") is True:
        return False
    return (
        record.get("balance") is not None
        or record.get("market_value") is not None
        or record.get("value") is not None
    )


def _account_match_key(acc: dict[str, Any]) -> str:
    iban = _normalize_iban(acc.get("iban"))
    if iban and len(iban) >= 10:
        return f"iban:{iban}"
    slug = normalize_institution_slug(
        str(acc.get("broker") or acc.get("bank_name") or acc.get("name") or "")
    )
    cat = str(acc.get("account_category") or acc.get("account_type") or "cash").lower()
    if cat in ("checking", "giro", "girokonto"):
        cat = "checking"
    elif cat in (
        "savings",
        "tagesgeld",
        "extra-konto",
        "cash",
        "settlement",
        "broker_cash",
    ):
        cat = "cash"
    return f"inst:{slug}:{cat}"


def _slug_cat_key(acc: dict[str, Any]) -> str:
    slug = normalize_institution_slug(
        str(acc.get("broker") or acc.get("bank_name") or acc.get("name") or "")
    )
    cat = str(
        acc.get("account_category")
        or acc.get("account_type")
        or acc.get("category")
        or "cash"
    ).lower()
    if cat in ("checking", "giro", "girokonto"):
        cat = "checking"
    elif cat in ("savings", "tagesgeld", "sparkonto"):
        cat = "savings"
    return f"slug:{slug}:{cat}"


def _is_generic_account_name(name: str) -> bool:
    s = str(name or "").strip()
    if not s:
        return True
    if re.match(r"^xxx-\d{3,4}$", s, re.I):
        return True
    if re.match(r"^[A-Z]{2}\d{12,}$", s.replace(" ", "").upper()):
        return True
    return s.lower() in ("checking account", "cash", "account", "konto")


def deduplicate_cash_accounts(
    accounts: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Merge duplicate cash accounts dynamically by IBAN or (institution, category)."""
    groups: dict[str, list[dict[str, Any]]] = {}
    slug_to_iban_key: dict[str, str] = {}
    for acc in accounts:
        norm_acc = dict(acc)
        if norm_acc.get("broker"):
            norm_acc["broker"] = canonical_institution_name(str(norm_acc["broker"]))
        iban = _normalize_iban(norm_acc.get("iban"))
        sc_key = _slug_cat_key(norm_acc)
        if iban and len(iban) >= 10:
            key = f"iban:{iban}"
            slug_to_iban_key.setdefault(sc_key, key)
            if sc_key in groups:
                groups.setdefault(key, []).extend(groups.pop(sc_key))
        else:
            key = slug_to_iban_key.get(sc_key, sc_key)
        groups.setdefault(key, []).append(norm_acc)

    merged: list[dict[str, Any]] = []
    dedup_labels: list[str] = []

    for items in groups.values():
        ordered = sorted(
            items,
            key=lambda x: (0 if _is_healthy(x) else 1, _priority_of(x)),
        )
        primary = dict(ordered[0])
        for secondary in ordered[1:]:
            for field in ("iban", "interest_rate", "currency", "display_name"):
                if not primary.get(field) and secondary.get(field):
                    primary[field] = secondary[field]
            # Prefer descriptive human account names over XXX-NNNN or raw IBANs
            if _is_generic_account_name(
                str(primary.get("name") or "")
            ) and not _is_generic_account_name(str(secondary.get("name") or "")):
                primary["name"] = secondary["name"]
            sec_bal = float(secondary.get("balance") or 0.0)
            sec_prov = str(
                secondary.get("provider") or secondary.get("broker") or "secondary"
            )
            dedup_labels.append(
                f"{primary.get('broker', 'Bank')}: {secondary.get('name', 'Account')} [{sec_prov}] ({sec_bal:.2f} EUR)"
            )
        merged.append(primary)
    return merged, dedup_labels


def _tx_source_priority(source: str) -> int:
    s = source.strip().lower()
    if s == "moneymanager":
        return 3
    if s.startswith("import") or s == "finanzfluss":
        return 2
    if s in ("enable_banking", "psd2") or "psd2" in s:
        return 1
    return 0


def deduplicate_transactions(
    transactions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deduplicate transactions across sources (FinTS > PSD2 > Import > MoneyManager) and flag PayPal pass-throughs."""
    primary_sigs: list[tuple[str, float]] = []
    primary_by_bank: list[tuple[str, str, float, str]] = []
    non_mm_by_ord: dict[int, list[tuple[bool, float, str, dict[str, Any]]]] = {}
    seen_ids: set[str] = set()
    kept: list[dict[str, Any]] = []

    ordered = sorted(
        transactions,
        key=lambda t: (
            _tx_source_priority(str(t.get("source") or "")),
            str(t.get("date") or ""),
        ),
    )
    for raw_tx in ordered:
        tx = dict(raw_tx)
        tx_id = str(tx.get("id") or "")
        if tx_id and tx_id in seen_ids:
            continue
        src = str(tx.get("source") or "").lower()
        prio = _tx_source_priority(src)
        date_str = str(tx.get("date") or "")[:10]
        amt = round(float(tx.get("amount") or 0.0), 2)
        bank_slug = normalize_institution_slug(
            str(tx.get("bank_name") or tx.get("account_id") or "")
        )

        if src == "moneymanager" and date_str:
            mm_name = str(tx.get("applicant_name") or "").strip()
            mm_cat = str(tx.get("mm_category") or "").strip()
            mm_note = str(tx.get("purpose") or "").strip()
            mm_tokens = set(re.findall(r"[a-z0-9]{4,}", f"{mm_name} {mm_note}".lower()))
            mm_pay = str(tx.get("payment_method") or tx.get("account_id") or "").lower()
            is_mm_paypal = "paypal" in mm_pay
            matched_primary: dict[str, Any] | None = None
            try:
                target_ord = date.fromisoformat(date_str).toordinal()
            except ValueError:
                target_ord = None

            if target_ord is not None:
                window_cands: list[tuple[int, float, str, dict[str, Any]]] = []
                for d_ord in range(target_ord - 4, target_ord + 5):
                    for is_pp, c_amt, c_txt, cand in non_mm_by_ord.get(d_ord, ()):
                        pp_rank = 0 if (is_mm_paypal and is_pp) else 1
                        window_cands.append((pp_rank, c_amt, c_txt, cand))
                if is_mm_paypal and len(window_cands) > 1:
                    window_cands.sort(key=lambda item: item[0])

                for _, c_amt, c_txt, cand in window_cands:
                    c_dt = str(cand.get("date") or "")[:10]
                    dd = abs(_date_diff_days(c_dt, date_str))
                    if dd > 2:
                        m_ku = re.search(r"kaufumsatz\s*(\d{2})\.(\d{2})", c_txt)
                        if m_ku and len(c_dt) >= 4 and c_dt[:4].isdigit():
                            ku_dt = f"{c_dt[:4]}-{m_ku.group(2)}-{m_ku.group(1)}"
                            dd = min(dd, abs(_date_diff_days(ku_dt, date_str)))
                    if abs(c_amt - amt) <= 0.01 and dd <= 4:
                        matched_primary = cand
                        break
                    if abs(c_amt - amt) <= 0.50 and dd <= 4 and mm_tokens:
                        if any(tok in c_txt for tok in mm_tokens):
                            matched_primary = cand
                            break
                    # Annual 12M split-linker: e.g. MM 9.04 EUR ("108,43€" / "12M") vs bank debit -108.43 EUR
                    if (
                        amt < 0
                        and c_amt < 0
                        and dd <= 4
                        and abs(c_amt * 1 - amt * 12) <= 0.50
                        and (
                            "12m" in f"{mm_name} {mm_note}".lower()
                            or "jahres" in f"{mm_name} {mm_note}".lower()
                            or f"{abs(c_amt):.2f}".replace(".", ",") in mm_note
                            or f"{abs(c_amt):.2f}" in mm_note
                        )
                    ):
                        matched_primary = cand
                        matched_primary["amortize_months"] = 12
                        matched_primary["dedup_reason"] = "annual_split_linked"
                        break
            if matched_primary is not None:
                c_app = str(matched_primary.get("applicant_name") or "").strip()
                if mm_name and (not c_app or c_app.upper().startswith(("DE", "VISA"))):
                    matched_primary["display_name"] = mm_name
                if mm_cat and not matched_primary.get("mm_category"):
                    matched_primary["mm_category"] = mm_cat
                if mm_note and not matched_primary.get("mm_note"):
                    matched_primary["mm_note"] = mm_note
                if tx.get("payment_method") and not matched_primary.get(
                    "payment_method"
                ):
                    matched_primary["payment_method"] = str(tx["payment_method"])
                if tx.get("detail") and not matched_primary.get("detail"):
                    matched_primary["detail"] = str(tx["detail"])
                if tx.get("book") and not matched_primary.get("book"):
                    matched_primary["book"] = str(tx["book"])
                matched_primary["enriched_from"] = "moneymanager"
                continue
        elif date_str:
            # Cross-source same-bank deduplication (e.g. FinTS + PSD2 for same bank)
            is_bank_dup = bool(bank_slug) and any(
                p_slug == bank_slug
                and p_src != src
                and abs(p_amt - amt) <= 0.01
                and abs(_date_diff_days(p_date, date_str)) <= 2
                for p_slug, p_date, p_amt, p_src in primary_by_bank
            )
            if is_bank_dup and prio > 0:
                continue
            primary_sigs.append((date_str, amt))
            if bank_slug:
                primary_by_bank.append((bank_slug, date_str, amt, src))

        if tx_id:
            seen_ids.add(tx_id)
        kept.append(tx)
        if src != "moneymanager" and date_str:
            try:
                c_ord = date.fromisoformat(date_str).toordinal()
            except ValueError:
                c_ord = None
            if c_ord is not None:
                is_pp = (
                    "paypal" in str(tx.get("account_id") or "").lower()
                    or "paypal" in str(tx.get("bank_name") or "").lower()
                )
                c_txt = (
                    f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
                )
                non_mm_by_ord.setdefault(c_ord, []).append((is_pp, amt, c_txt, tx))

    # Flag PayPal pass-through bank debits when matching PayPal transaction exists within +-3 days
    paypal_debits: list[tuple[str, float]] = [
        (str(t.get("date") or "")[:10], abs(round(float(t.get("amount") or 0.0), 2)))
        for t in kept
        if float(t.get("amount") or 0.0) < 0
        and (
            "paypal" in str(t.get("account_id") or "").lower()
            or "paypal" in str(t.get("bank_name") or "").lower()
        )
    ]
    if paypal_debits:
        for tx in kept:
            amt = round(float(tx.get("amount") or 0.0), 2)
            if amt >= 0:
                continue
            acc_low = str(tx.get("account_id") or "").lower()
            bank_low = str(tx.get("bank_name") or "").lower()
            if "paypal" in acc_low or "paypal" in bank_low:
                continue
            txt = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
            dt = str(tx.get("date") or "")[:10]
            if dt and ("paypal" in txt or "pp." in txt):
                if any(
                    abs(pp_amt - abs(amt)) <= 0.01
                    and abs(_date_diff_days(pp_dt, dt)) <= 3
                    for pp_dt, pp_amt in paypal_debits
                ):
                    tx["is_internal"] = True
                    tx["dedup_reason"] = "paypal_passthrough"

    kept.sort(key=lambda t: str(t.get("date") or ""), reverse=True)
    return kept


def _date_diff_days(a: str, b: str) -> int:
    try:
        from datetime import date

        return (date.fromisoformat(a) - date.fromisoformat(b)).days
    except ValueError:
        return 999


def deduplicate_positions(positions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge duplicate depot positions dynamically by (broker_slug, ISIN/ticker)."""
    primary_isins = {
        str(p.get("isin") or "").strip().upper()
        for p in positions
        if _priority_of(p) <= 3 and p.get("isin")
    }
    groups: dict[str, list[dict[str, Any]]] = {}
    ticker_to_isin: dict[str, str] = {}
    for pos in positions:
        isin = str(pos.get("isin") or "").strip().upper()
        if _priority_of(pos) >= 4 and isin and isin in primary_isins:
            continue
        broker = normalize_institution_slug(str(pos.get("broker") or "unknown"))
        ticker = str(pos.get("ticker") or pos.get("symbol") or "").strip().upper()
        tkey = f"{broker}:T:{ticker}" if ticker else ""
        if isin:
            ikey = f"{broker}:I:{isin}"
            if tkey:
                ticker_to_isin.setdefault(tkey, ikey)
                if tkey in groups:
                    groups.setdefault(ikey, []).extend(groups.pop(tkey))
            key = ikey
        elif tkey:
            key = ticker_to_isin.get(tkey, tkey)
        else:
            key = f"{broker}:N:{str(pos.get('name') or 'unknown').strip().lower()}"
        groups.setdefault(key, []).append(pos)

    merged: list[dict[str, Any]] = []
    for items in groups.values():
        ordered = sorted(
            items,
            key=lambda x: (0 if _is_healthy(x) else 1, _priority_of(x)),
        )
        primary = dict(ordered[0])
        for secondary in ordered[1:]:
            for field in ("isin", "ticker", "name", "asset_class", "instrument_type"):
                if not primary.get(field) and secondary.get(field):
                    primary[field] = secondary[field]
        merged.append(primary)
    return merged
