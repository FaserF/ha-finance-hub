"""Cashflow, categorization, internal-transfer deduplication, and subscription analytics."""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .smart_recurring import (
    apply_annual_amortization,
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
        except OSError, ValueError:
            pass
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


def _find_matched_transfer_ids(transactions: list[dict[str, Any]]) -> set[str]:
    """Detect paired opposite-amount transfers between different own accounts within 3 days."""
    matched: set[str] = set()
    parsed: list[tuple[str, str, float, datetime]] = []
    for tx in transactions:
        tx_id = str(tx.get("id") or "")
        acc_id = str(tx.get("account_id") or "")
        amt = round(float(tx.get("amount") or 0.0), 2)
        if not tx_id or amt == 0.0:
            continue
        try:
            dt = datetime.strptime(str(tx.get("date") or "")[:10], "%Y-%m-%d")
        except ValueError:
            continue
        parsed.append((tx_id, acc_id, amt, dt))

    used: set[str] = set()
    for i, (id_a, acc_a, amt_a, dt_a) in enumerate(parsed):
        if id_a in used or amt_a >= 0:
            continue
        for j in range(i + 1, len(parsed)):
            id_b, acc_b, amt_b, dt_b = parsed[j]
            if id_b in used or acc_a == acc_b:
                continue
            if round(amt_a + amt_b, 2) == 0.0 and abs((dt_a - dt_b).days) <= 3:
                matched.add(id_a)
                matched.add(id_b)
                used.add(id_a)
                used.add(id_b)
                break
    return matched


def compute_auto_budgets(
    transactions: list[dict[str, Any]],
    existing_budgets: dict[str, float] | None = None,
    *,
    own_ibans: set[str] | None = None,
    own_names: set[str] | None = None,
    custom_rules: list[dict[str, str]] | None = None,
    excluded_tx_ids: set[str] | None = None,
    excluded_accounts: set[str] | None = None,
    months: int = 6,
) -> dict[str, float]:
    """Derive clean median monthly category budgets from trailing full months, preserving existing limits."""
    from statistics import median

    existing = {str(k): float(v) for k, v in (existing_budgets or {}).items()}
    now = datetime.now(UTC)
    current_ym = now.strftime("%Y-%m")
    cutoff = (now - timedelta(days=max(90, months * 32))).strftime("%Y-%m")
    ex_tx = excluded_tx_ids or set()
    ex_acc = excluded_accounts or set()
    ibans = own_ibans or set()

    per_cat_month: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for tx in transactions:
        tx_id = str(tx.get("id") or "")
        acc_id = str(tx.get("account_id") or "")
        if tx_id in ex_tx or acc_id in ex_acc:
            continue
        if str(tx.get("source") or "") == "paperless_pending":
            continue
        ym = str(tx.get("date") or "")[:7]
        if len(ym) != 7 or ym >= current_ym or ym < cutoff:
            continue
        amt = float(tx.get("amount") or 0.0)
        if amt >= 0:
            continue
        if bool(tx.get("is_internal")) or is_internal_transfer(tx, ibans, own_names):
            continue
        cat = categorize_transaction(tx, custom_rules)
        if cat in (
            "Internal",
            "Investments",
            "Salary",
            "Side Income & Sales",
            "Other Income",
        ):
            continue
        per_cat_month[cat][ym] += abs(amt)

    merged = dict(existing)
    for cat, month_map in per_cat_month.items():
        if cat in existing:
            continue
        vals = [v for v in month_map.values() if v > 0]
        if len(vals) < 2:
            continue
        buffered = median(vals) * 1.10
        if buffered <= 100:
            rounded = round((int((buffered + 9) // 10)) * 10.0, 2)
        elif buffered <= 500:
            rounded = round((int((buffered + 24) // 25)) * 25.0, 2)
        else:
            rounded = round((int((buffered + 49) // 50)) * 50.0, 2)
        if rounded > 0:
            merged[cat] = rounded
    return merged


def compute_category_stats_summary(
    transactions: list[dict[str, Any]],
    *,
    own_ibans: set[str],
    own_names: set[str] | None = None,
    custom_rules: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Aggregate expense & income categories across ALL non-internal transactions (by year, YTD, month)."""
    now = datetime.now(UTC)
    cur_year = now.strftime("%Y")
    today_iso = now.strftime("%Y-%m-%d")
    matched_ids = _find_matched_transfer_ids(transactions)

    by_year: dict[str, dict[str, dict[str, float]]] = {}
    by_month: dict[str, dict[str, dict[str, float]]] = {}
    ytd: dict[str, dict[str, float]] = {"expense": {}, "income": {}}

    for tx in transactions:
        tx_date = str(tx.get("date") or "")[:10]
        if len(tx_date) < 7:
            continue
        if (
            bool(tx.get("is_internal"))
            or str(tx.get("id") or "") in matched_ids
            or is_internal_transfer(tx, own_ibans, own_names)
        ):
            continue
        amt = float(tx.get("amount") or 0.0)
        if amt == 0.0:
            continue
        mode = "income" if amt > 0 else "expense"
        abs_amt = abs(amt)
        cat = categorize_transaction(tx, custom_rules)
        yr = tx_date[:4]
        ym = tx_date[:7]

        yr_bucket = by_year.setdefault(yr, {"expense": {}, "income": {}})
        yr_bucket[mode][cat] = yr_bucket[mode].get(cat, 0.0) + abs_amt

        mo_bucket = by_month.setdefault(ym, {"expense": {}, "income": {}})
        mo_bucket[mode][cat] = mo_bucket[mode].get(cat, 0.0) + abs_amt

        if yr == cur_year and tx_date <= today_iso:
            ytd[mode][cat] = ytd[mode].get(cat, 0.0) + abs_amt

    def _round_map(m: dict[str, float]) -> dict[str, float]:
        return {
            k: round(v, 2)
            for k, v in sorted(m.items(), key=lambda i: i[1], reverse=True)
        }

    recent_months = sorted(by_month.keys())[-18:]
    return {
        "available_years": sorted(by_year.keys(), reverse=True),
        "by_year": {
            yr: {
                "expense": _round_map(v["expense"]),
                "income": _round_map(v["income"]),
            }
            for yr, v in sorted(by_year.items(), reverse=True)
        },
        "ytd": {
            "expense": _round_map(ytd["expense"]),
            "income": _round_map(ytd["income"]),
        },
        "by_month": {
            ym: {
                "expense": _round_map(by_month[ym]["expense"]),
                "income": _round_map(by_month[ym]["income"]),
            }
            for ym in recent_months
        },
    }


def _enrich_subscription_schedule(
    subscriptions: list[dict[str, Any]],
    active_txs: list[dict[str, Any]],
    target_month: str,
    now_day: int,
    recurring_rules: list[dict[str, Any]] | None = None,
) -> tuple[float, float]:
    """Attach typical debit day & charged-this-month flags, returning (monthly_fixed_total, upcoming_fixed_this_month)."""
    from statistics import median

    monthly_fixed_total = 0.0
    upcoming_fixed = 0.0
    target_y, target_m = (int(target_month[:4]), int(target_month[5:7]))

    for sub in subscriptions:
        last_str = str(sub.get("last_date") or "")[:10]
        cadence = str(sub.get("cadence") or "monthly").lower()
        amt = float(sub.get("amount") or 0.0)
        mo_cost = float(sub.get("monthly_cost") or amt)
        name_low = str(sub.get("name") or sub.get("merchant") or "").lower().strip()

        # Check activity age
        is_active = True
        if len(last_str) == 10:
            try:
                last_dt = datetime.strptime(last_str, "%Y-%m-%d").replace(tzinfo=UTC)
                age_days = (datetime.now(UTC) - last_dt).days
                max_days = (
                    385
                    if cadence == "yearly"
                    else 200
                    if cadence == "semiannual"
                    else 110
                    if cadence == "quarterly"
                    else 48
                )
                is_active = age_days <= max_days
            except ValueError:
                is_active = True
        sub["is_active"] = is_active
        if not is_active:
            continue

        monthly_fixed_total += mo_cost

        # Estimate typical day-of-month
        charge_days: list[int] = []
        if name_low:
            for tx in active_txs:
                dt_s = str(tx.get("date") or "")[:10]
                if len(dt_s) != 10 or float(tx.get("amount") or 0.0) >= 0:
                    continue
                hay = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
                if name_low[:10] in hay:
                    try:
                        charge_days.append(int(dt_s[8:10]))
                    except ValueError:
                        continue
        if charge_days:
            typical_day = int(round(median(charge_days)))
        elif len(last_str) == 10 and last_str[8:10].isdigit():
            typical_day = int(last_str[8:10])
        else:
            typical_day = 15
        sub["typical_day"] = max(1, min(28, typical_day))

        already_charged = last_str.startswith(target_month)
        sub["already_charged_this_month"] = already_charged

        due_this_month = cadence in ("monthly", "weekly", "biweekly")
        if cadence in ("quarterly", "semiannual", "yearly") and len(last_str) == 10:
            try:
                ly, lm = int(last_str[:4]), int(last_str[5:7])
                months_since = (target_y - ly) * 12 + (target_m - lm)
                step = (
                    3
                    if cadence == "quarterly"
                    else 6
                    if cadence == "semiannual"
                    else 12
                )
                due_this_month = months_since > 0 and months_since % step == 0
            except ValueError:
                due_this_month = False

        if due_this_month and not already_charged and sub["typical_day"] >= now_day:
            upcoming_fixed += amt

    # Add manual recurring expense rules still due this month
    for rule in recurring_rules or []:
        if str(rule.get("tx_type") or "expense") != "expense":
            continue
        r_start = str(rule.get("start_date") or "")[:10]
        r_day = (
            int(r_start[8:10]) if len(r_start) == 10 and r_start[8:10].isdigit() else 1
        )
        r_amt = float(rule.get("amount") or 0.0)
        if str(rule.get("cadence") or "monthly") == "monthly":
            if r_day > now_day:
                upcoming_fixed += r_amt

    return round(monthly_fixed_total, 2), round(upcoming_fixed, 2)


def compute_cashflow_analytics(
    transactions: list[dict[str, Any]],
    *,
    own_ibans: set[str],
    own_names: set[str] | None = None,
    custom_rules: list[dict[str, str]] | None = None,
    budgets: dict[str, float] | None = None,
    reference_month: str | None = None,
    amortize_annual_in_stats: bool = False,
    excluded_tx_ids: set[str] | None = None,
    excluded_accounts: set[str] | None = None,
    recurring_rules: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute rolling 30-day & monthly income, expenses, savings rate, budgets, and subscriptions."""
    now = datetime.now(UTC)
    target_month = reference_month or now.strftime("%Y-%m")
    cutoff_30d = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    ex_tx = excluded_tx_ids or set()
    ex_acc = excluded_accounts or set()
    active_txs = [
        tx
        for tx in transactions
        if str(tx.get("id") or "") not in ex_tx
        and str(tx.get("account_id") or "") not in ex_acc
    ]
    matched_ids = _find_matched_transfer_ids(active_txs)

    income_30d = 0.0
    expenses_30d = 0.0
    excluded_30d = 0
    by_category_30d: dict[str, float] = defaultdict(float)
    tx_count_30d = 0

    month_income = 0.0
    month_expenses = 0.0
    by_category_month: dict[str, float] = defaultdict(float)

    for tx in active_txs:
        tx_date = str(tx.get("date") or "")[:10]
        if not tx_date:
            continue
        in_30d = (
            tx_date.startswith(reference_month)
            if reference_month
            else tx_date >= cutoff_30d
        )
        in_month = tx_date.startswith(target_month)
        if not in_30d and not in_month:
            continue

        internal = str(tx.get("id") or "") in matched_ids or is_internal_transfer(
            tx, own_ibans, own_names
        )
        amount = float(tx.get("amount") or 0.0)
        category = (
            categorize_transaction(tx, custom_rules) if not internal else "Internal"
        )

        if in_30d:
            tx_count_30d += 1
            if internal:
                excluded_30d += 1
            elif amount >= 0:
                income_30d += amount
            else:
                abs_amt = abs(amount)
                expenses_30d += abs_amt
                by_category_30d[category] += abs_amt

        if in_month and not internal:
            if amount >= 0:
                month_income += amount
            else:
                abs_amt = abs(amount)
                month_expenses += abs_amt
                by_category_month[category] += abs_amt

    balance_30d = income_30d - expenses_30d
    savings_rate_30d = (balance_30d / income_30d * 100.0) if income_30d > 0 else 0.0
    savings_rate_30d = max(-100.0, min(100.0, savings_rate_30d))

    budget_map = budgets or {}
    budget_buckets: dict[str, dict[str, float]] = {}
    total_budget_limit = 0.0
    total_budget_spent = 0.0
    for cat, limit_val in budget_map.items():
        spent_val = round(by_category_month.get(cat, 0.0), 2)
        limit_num = round(float(limit_val), 2)
        total_budget_limit += limit_num
        total_budget_spent += spent_val
        budget_buckets[cat] = {
            "limit": limit_num,
            "spent": spent_val,
            "remaining": round(limit_num - spent_val, 2),
        }

    subscriptions = detect_subscriptions(
        active_txs, own_ibans, amortize_annual=amortize_annual_in_stats
    )
    monthly_fixed_total, upcoming_fixed_this_month = _enrich_subscription_schedule(
        subscriptions, active_txs, target_month, now.day, recurring_rules
    )
    subs_monthly_cost = sum(s["monthly_cost"] for s in subscriptions)
    price_hikes = [s for s in subscriptions if s.get("price_alert") == "price_hike"]
    category_stats = compute_category_stats_summary(
        active_txs,
        own_ibans=own_ibans,
        own_names=own_names,
        custom_rules=custom_rules,
    )

    monthly_buckets: dict[str, dict[str, float]] = defaultdict(
        lambda: {"income": 0.0, "expenses": 0.0}
    )
    for tx in active_txs:
        ym = str(tx.get("date") or "")[:7]
        if len(ym) != 7:
            continue
        if str(tx.get("id") or "") in matched_ids or is_internal_transfer(
            tx, own_ibans, own_names
        ):
            continue
        amt = float(tx.get("amount") or 0.0)
        if amt >= 0:
            monthly_buckets[ym]["income"] += amt
        else:
            monthly_buckets[ym]["expenses"] += abs(amt)
    if amortize_annual_in_stats:
        apply_annual_amortization(
            monthly_buckets,
            subscriptions,
            active_txs,
            own_ibans,
            is_internal_transfer,
        )
    monthly_series = [
        {
            "month": ym,
            "income": round(vals["income"], 2),
            "expenses": round(vals["expenses"], 2),
        }
        for ym, vals in sorted(monthly_buckets.items())[-6:]
    ]

    return {
        "window": target_month if reference_month else "rolling_30d",
        "month": target_month,
        "monthly_income": round(income_30d, 2),
        "monthly_expenses": round(expenses_30d, 2),
        "monthly_balance": round(balance_30d, 2),
        "monthly_savings_rate": round(savings_rate_30d, 1),
        "income_30d": round(income_30d, 2),
        "expenses_30d": round(expenses_30d, 2),
        "net_cashflow_30d": round(balance_30d, 2),
        "savings_rate_30d": round(savings_rate_30d, 1),
        "current_month_income": round(month_income, 2),
        "current_month_expenses": round(month_expenses, 2),
        "monthly_series": monthly_series,
        "category_stats": category_stats,
        "monthly_fixed_total": monthly_fixed_total,
        "upcoming_fixed_this_month": upcoming_fixed_this_month,
        "bookings": extract_security_bookings(transactions),
        "month_transaction_count": tx_count_30d,
        "total_transaction_count": len(transactions),
        "excluded_internal_transfers": excluded_30d,
        "by_category": {
            k: round(v, 2)
            for k, v in sorted(
                by_category_30d.items(), key=lambda i: i[1], reverse=True
            )
        },
        "budget_total_limit": round(total_budget_limit, 2),
        "budget_total_spent": round(total_budget_spent, 2),
        "budget_total_remaining": round(total_budget_limit - total_budget_spent, 2),
        "budget_buckets": budget_buckets,
        "subscriptions_count": len(subscriptions),
        "subscriptions_monthly_cost": round(subs_monthly_cost, 2),
        "subscriptions": subscriptions[:25],
        "price_hikes": price_hikes,
        "amortize_annual_in_stats": amortize_annual_in_stats,
        "recent_transactions": [
            t
            for t in active_txs
            if str(t.get("id") or "") not in matched_ids
            and not is_internal_transfer(t, own_ibans, own_names)
        ][:20],
    }


from .plus_features import compute_yield_and_tax_summary, extract_security_bookings  # noqa: E402, F401
