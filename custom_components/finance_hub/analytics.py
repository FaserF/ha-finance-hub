"""Cashflow, categorization, internal-transfer deduplication, and subscription analytics."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

INTERNAL_TRANSFER_KEYWORDS = (
    "umbuchung",
    "eigenübertrag",
    "eigenuebertrag",
    "trade republic",
    "trading 212",
    "trading212",
    "ing extra-konto",
    "extra-konto",
    "verrechnungskonto",
    "verr.kto",
    "verr.",
    "internal transfer",
    "wp.abrechnung",
    "wertpapierabrechnung",
    "übertrag",
    "uebertrag",
    "sparen",
    "auszahlung extra-konto",
    "einzahlung extra-konto",
)

DEFAULT_CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Salary", ("gehalt", "lohn", "salary", "payroll", "bezüge", "entgelt")),
    (
        "Housing",
        (
            "miete",
            "rent",
            "hausverwaltung",
            "nebenkosten",
            "wohnung",
            "strom",
            "gas",
            "stadtwerke",
        ),
    ),
    (
        "Groceries",
        (
            "rewe",
            "edeka",
            "aldi",
            "lidl",
            "kaufland",
            "penny",
            "netto",
            "norma",
            "tegut",
            "denns",
        ),
    ),
    (
        "Dining",
        (
            "lieferando",
            "uber eats",
            "wolt",
            "restaurant",
            "cafe",
            "bäckerei",
            "mcdonald",
            "burger",
            "pizza",
        ),
    ),
    (
        "Transport",
        (
            "deutsche bahn",
            "db vertrieb",
            "mvg",
            "tankstelle",
            "aral",
            "shell",
            "esso",
            "uber",
            "bolt",
            "deutschlandticket",
        ),
    ),
    (
        "Subscriptions",
        (
            "netflix",
            "spotify",
            "apple.com",
            "google *",
            "amazon prime",
            "youtube",
            "disney",
            "icloud",
            "chatgpt",
            "openai",
            "gym",
            "fitness",
        ),
    ),
    (
        "Investments",
        (
            "sparplan",
            "wertpapier",
            "etf",
            "depot",
            "dividende",
            "zins/dividende",
            "zinsgutschrift",
            "ausschüttung",
            "kapitalertrag",
        ),
    ),
    (
        "Shopping",
        ("amazon", "paypal", "zalando", "ikea", "mediamarkt", "saturn", "apple store"),
    ),
    (
        "Insurance",
        (
            "versicherung",
            "allianz",
            "huk",
            "axa",
            "ergo",
            "techniker krankenkasse",
            "aok",
        ),
    ),
    ("Telecom", ("telekom", "vodafone", "o2", "telefonica", "1&1", "congstar")),
]


def is_internal_transfer(
    tx: dict[str, Any],
    own_ibans: set[str],
    own_names: set[str] | None = None,
) -> bool:
    """Return True if a transaction is an internal transfer between own accounts or brokers."""
    haystack = f"{tx.get('purpose', '')} {tx.get('applicant_name', '')}".lower().strip()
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

    mm_cat = str(tx.get("mm_category") or "").strip()
    if mm_cat:
        return mm_cat

    amount = float(tx.get("amount") or 0.0)
    return "Other Income" if amount > 0 else "Other"


_VISA_MERCHANT_RE = re.compile(r"^visa\s+(.+?)(?:\s+nr\s+xxxx|\s+dekaufumsatz|$)", re.I)
_DIVIDEND_ISIN_RE = re.compile(r"zins/dividende\s*isin\s+[a-z0-9]{12}\s+(.+)", re.I)


def extract_counterparty_fallback(tx: dict[str, Any]) -> str:
    """Derive a readable counterparty when applicant_name is empty."""
    existing = str(tx.get("applicant_name") or "").strip()
    if existing:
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


def enrich_transactions(
    transactions: list[dict[str, Any]],
    *,
    own_ibans: set[str],
    own_names: set[str] | None = None,
    custom_rules: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Attach computed applicant_name fallback, category, and is_internal to transactions."""
    matched_ids = _find_matched_transfer_ids(transactions)
    out: list[dict[str, Any]] = []
    for tx in transactions:
        internal = (
            bool(tx.get("is_internal"))
            or str(tx.get("id") or "") in matched_ids
            or is_internal_transfer(tx, own_ibans, own_names)
        )
        applicant = extract_counterparty_fallback(tx)
        category = (
            "Internal" if internal else categorize_transaction(tx, custom_rules)
        )
        out.append(
            {
                **tx,
                "applicant_name": applicant,
                "category": category,
                "is_internal": internal,
            }
        )
    return out


_MERCHANT_PREFIX_RE = re.compile(
    r"^(?:visa|sepa|lastschrift|ec|kartenzahlung)\s+", re.IGNORECASE
)
_MERCHANT_CARD_SUFFIX_RE = re.compile(r"\*{2,}\d+\*?$")
_SUBSCRIPTION_IBAN_PREFIX_RE = re.compile(
    r"^(?:DE\d{20}|[A-Z]{2}\d{2}[A-Z0-9]{10,26}?)(?=[A-Z][a-z]|\s|$)\s*"
)
_NON_SUBSCRIPTION_CATEGORIES = frozenset({"Groceries", "Dining"})


def _normalize_subscription_merchant(tx: dict[str, Any]) -> str:
    """Normalize merchant name by stripping payment method prefixes and card tokens."""
    merchant = str(tx.get("applicant_name") or "").strip()
    if not merchant:
        merchant = str(tx.get("purpose") or "").strip()[:32]
    norm = " ".join(merchant.lower().split())
    norm = _MERCHANT_PREFIX_RE.sub("", norm).strip()
    norm = _MERCHANT_CARD_SUFFIX_RE.sub("", norm).strip()
    return norm


def _cluster_by_amount(
    items: list[dict[str, Any]],
) -> list[list[tuple[datetime, float, dict[str, Any]]]]:
    """Group a merchant's debits into clusters within +-15% amount tolerance."""
    parsed: list[tuple[datetime, float, dict[str, Any]]] = []
    for item in sorted(items, key=lambda t: str(t.get("date") or "")):
        try:
            dt = datetime.strptime(str(item["date"])[:10], "%Y-%m-%d")
            amt = abs(float(item["amount"]))
        except (KeyError, ValueError, TypeError):
            continue
        if amt > 0:
            parsed.append((dt, amt, item))

    clusters: list[list[tuple[datetime, float, dict[str, Any]]]] = []
    for entry in parsed:
        _, amt, _ = entry
        placed = False
        for cluster in clusters:
            mean_amt = sum(c[1] for c in cluster) / len(cluster)
            if mean_amt > 0 and abs(amt - mean_amt) / mean_amt <= 0.15:
                cluster.append(entry)
                placed = True
                break
        if not placed:
            clusters.append([entry])
    return clusters


def detect_subscriptions(
    transactions: list[dict[str, Any]],
    own_ibans: set[str],
) -> list[dict[str, Any]]:
    """Detect recurring debit subscriptions from transaction history."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for tx in transactions:
        amount = float(tx.get("amount") or 0.0)
        if amount >= 0 or is_internal_transfer(tx, own_ibans):
            continue
        if categorize_transaction(tx) in _NON_SUBSCRIPTION_CATEGORIES:
            continue
        norm_merchant = _normalize_subscription_merchant(tx)
        if not norm_merchant:
            continue
        grouped[norm_merchant].append(tx)

    subscriptions: list[dict[str, Any]] = []
    for norm_merchant, items in grouped.items():
        if len(items) < 2:
            continue
        for cluster in _cluster_by_amount(items):
            if len(cluster) < 2:
                continue
            dates = [c[0] for c in cluster]
            amounts = [c[1] for c in cluster]
            avg_amount = sum(amounts) / len(amounts)
            if avg_amount <= 0:
                continue
            max_dev = max(abs(a - avg_amount) / avg_amount for a in amounts)
            if max_dev > 0.15:
                continue

            intervals = [(dates[i] - dates[i - 1]).days for i in range(1, len(dates))]
            avg_interval = sum(intervals) / len(intervals)
            if 25 <= avg_interval <= 35:
                cadence = "monthly"
                monthly_cost = avg_amount
            elif 80 <= avg_interval <= 100:
                cadence = "quarterly"
                monthly_cost = avg_amount / 3.0
            elif 350 <= avg_interval <= 380:
                cadence = "yearly"
                monthly_cost = avg_amount / 12.0
            else:
                continue

            last_tx = cluster[-1][2]
            raw_name = str(last_tx.get("applicant_name") or "").strip()
            clean_name = _SUBSCRIPTION_IBAN_PREFIX_RE.sub("", raw_name).strip()
            subscriptions.append(
                {
                    "name": clean_name or norm_merchant.title(),
                    "cadence": cadence,
                    "amount": round(avg_amount, 2),
                    "monthly_cost": round(monthly_cost, 2),
                    "occurrences": len(dates),
                    "last_date": last_tx.get("date", ""),
                }
            )

    subscriptions.sort(key=lambda s: s["monthly_cost"], reverse=True)
    return subscriptions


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


def compute_cashflow_analytics(
    transactions: list[dict[str, Any]],
    *,
    own_ibans: set[str],
    own_names: set[str] | None = None,
    custom_rules: list[dict[str, str]] | None = None,
    budgets: dict[str, float] | None = None,
    reference_month: str | None = None,
) -> dict[str, Any]:
    """Compute rolling 30-day & monthly income, expenses, savings rate, budgets, and subscriptions."""
    now = datetime.now(UTC)
    target_month = reference_month or now.strftime("%Y-%m")
    cutoff_30d = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    matched_ids = _find_matched_transfer_ids(transactions)

    income_30d = 0.0
    expenses_30d = 0.0
    excluded_30d = 0
    by_category_30d: dict[str, float] = defaultdict(float)
    tx_count_30d = 0

    month_income = 0.0
    month_expenses = 0.0
    by_category_month: dict[str, float] = defaultdict(float)

    for tx in transactions:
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

    subscriptions = detect_subscriptions(transactions, own_ibans)
    subs_monthly_cost = sum(s["monthly_cost"] for s in subscriptions)

    monthly_buckets: dict[str, dict[str, float]] = defaultdict(
        lambda: {"income": 0.0, "expenses": 0.0}
    )
    for tx in transactions:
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
        "current_month_income": round(month_income, 2),
        "current_month_expenses": round(month_expenses, 2),
        "monthly_series": monthly_series,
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
        "recent_transactions": [
            t
            for t in transactions
            if str(t.get("id") or "") not in matched_ids
            and not is_internal_transfer(t, own_ibans, own_names)
        ][:20],
    }


def compute_yield_and_tax_summary(
    transactions: list[dict[str, Any]],
    *,
    since_date: str | None = None,
) -> dict[str, float]:
    """Compute dividends, interest, realized gains, and taxes/fees from transactions."""
    dividends = 0.0
    interest = 0.0
    realized = 0.0
    taxes_fees = 0.0

    for tx in transactions:
        tx_date = str(tx.get("date") or "")[:10]
        if since_date and tx_date and tx_date < since_date:
            continue
        amt = float(tx.get("amount") or 0.0)
        text = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()

        if any(
            kw in text
            for kw in (
                "kapitalertragsteuer",
                "solidaritätszuschlag",
                "kirchensteuer",
                "quellensteuer",
                "ordergebühr",
                "transaktionskosten",
                "depotgebühr",
                "vorabpauschale",
            )
        ):
            taxes_fees += amt
        elif any(kw in text for kw in ("zins/dividende", "dividende", "ausschüttung")):
            if amt > 0:
                dividends += amt
        elif any(
            kw in text
            for kw in ("zinsgutschrift", "habenzinsen", "tagesgeldzins", "zinsen")
        ):
            if amt > 0:
                interest += amt
        elif any(
            kw in text for kw in ("wertpapierverkauf", "wp.abrechnung verkauf", "tilgung")
        ):
            realized += amt

    return {
        "dividends_eur": round(dividends, 2),
        "interest_eur": round(interest, 2),
        "realized_gains_eur": round(realized, 2),
        "taxes_fees_eur": round(taxes_fees, 2),
    }


def extract_security_bookings(transactions: list[dict[str, Any]]) -> dict[str, Any]:
    """Extract securities buy/sell/dividend bookings from transactions."""
    buys = 0
    sells = 0
    dividends = 0
    items: list[dict[str, Any]] = []
    for tx in transactions:
        purpose = str(tx.get("purpose") or "")
        low = f"{tx.get('applicant_name', '')} {purpose}".lower()
        amt = float(tx.get("amount") or 0.0)
        kind = ""
        if any(kw in low for kw in ("zins/dividende", "dividende", "ausschüttung")):
            kind = "Dividende"
            dividends += 1
        elif "wp.abrechnung" in low or "wertpapierabrechnung" in low or "sparplan" in low:
            if amt > 0 or "verkauf" in low:
                kind = "Verkauf"
                sells += 1
            else:
                kind = "Kauf"
                buys += 1
        if kind:
            items.append(
                {
                    "id": str(tx.get("id") or ""),
                    "date": str(tx.get("date") or "")[:10],
                    "name": extract_counterparty_fallback(tx) or purpose[:40],
                    "purpose": purpose[:100],
                    "kind": kind,
                    "amount": round(amt, 2),
                }
            )
    return {
        "buys_count": buys,
        "sells_count": sells,
        "dividends_count": dividends,
        "items": items[:100],
    }
