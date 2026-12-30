"""German banking-day payday pattern detection and salary-month forecast."""

from __future__ import annotations

import calendar
from collections import Counter
from datetime import date, timedelta
from functools import cache
from statistics import median
from typing import Any

from .smart_recurring import normalize_merchant_key

_SALARY_KEYWORDS = (
    "gehalt",
    "lohn",
    "bezüge",
    "besoldung",
    "entgelt",
    "salary",
    "payroll",
)
_SAVINGS_CATEGORIES = frozenset({"Investments", "Savings", "Sparen"})
_SECURITIES_MARKERS = (
    "wp.abrechnung",
    "wertpapierabrechnung",
    "verkauf isin",
    "kauf isin",
)


def _add_months(d: date, months: int) -> date:
    """Shift a date by a number of calendar months, clamping the day."""
    total = (d.year * 12 + d.month - 1) + months
    year, month_idx = divmod(total, 12)
    month = month_idx + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _easter_sunday(year: int) -> date:
    """Compute Gregorian Easter Sunday using the Anonymous algorithm."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month, day = divmod(h + el - 7 * m + 114, 31)
    return date(year, month, day + 1)


@cache
def _german_bank_holidays(year: int) -> frozenset[date]:
    """German federal bank holidays plus Dec 24 & Dec 31 (no SEPA settlement)."""
    easter = _easter_sunday(year)
    return frozenset(
        {
            date(year, 1, 1),
            easter - timedelta(days=2),  # Good Friday
            easter + timedelta(days=1),  # Easter Monday
            date(year, 5, 1),  # Labour Day
            easter + timedelta(days=39),  # Ascension Day
            easter + timedelta(days=50),  # Whit Monday
            date(year, 10, 3),  # German Unity Day
            date(year, 12, 24),  # Christmas Eve
            date(year, 12, 25),  # Christmas Day
            date(year, 12, 26),  # Boxing Day
            date(year, 12, 31),  # New Year's Eve
        }
    )


def is_banking_day(d: date) -> bool:
    """Return True if German banks process SEPA settlements on date d."""
    return d.weekday() < 5 and d not in _german_bank_holidays(d.year)


def _banking_days_of_month(year: int, month: int) -> list[date]:
    days_in_month = calendar.monthrange(year, month)[1]
    return [
        d
        for d in (date(year, month, day) for day in range(1, days_in_month + 1))
        if is_banking_day(d)
    ]


def _shift_to_banking_day(d: date, backward: bool) -> date:
    step = timedelta(days=-1 if backward else 1)
    while not is_banking_day(d):
        d += step
    return d


def _pattern_date(pattern: tuple[Any, ...], year: int, month: int) -> date:
    kind, value = pattern[0], pattern[1]
    if kind == "day":
        clamped = min(value, calendar.monthrange(year, month)[1])
        return _shift_to_banking_day(date(year, month, clamped), bool(pattern[2]))
    days = _banking_days_of_month(year, month)
    return days[-1 - value] if kind == "last" else days[value]


def _candidate_patterns(dates: list[date]) -> list[tuple[Any, ...]]:
    day_counts = Counter(d.day for d in dates if is_banking_day(d))
    candidates: list[tuple[Any, ...]] = [
        ("day", day, backward)
        for day, _ in day_counts.most_common(2)
        for backward in (True, False)
    ]
    for d in dates:
        bdays = _banking_days_of_month(d.year, d.month)
        if d in bdays:
            idx = bdays.index(d)
            if len(bdays) - 1 - idx <= 4:
                candidates.append(("last", len(bdays) - 1 - idx))
            if idx <= 4:
                candidates.append(("first", idx))
    if day_counts and day_counts.most_common(1)[0][0] >= 28:
        candidates.sort(key=lambda p: p[0] != "last")
    return list(dict.fromkeys(candidates))


def detect_payday_pattern(dates: list[date]) -> tuple[Any, ...] | None:
    """Detect the employer payday rule matching the majority of the last 6 paydays."""
    recent = sorted(set(dates))[-6:]
    if len(recent) < 2:
        return None
    best: tuple[Any, ...] | None = None
    best_hits = 0
    for pattern in _candidate_patterns(recent):
        hits = sum(
            1
            for d in recent
            if any(
                _pattern_date(pattern, m.year, m.month) == d
                for m in (_add_months(d.replace(day=1), off) for off in (-1, 0, 1))
            )
        )
        if hits > best_hits:
            best, best_hits = pattern, hits
    return best if best_hits * 2 > len(recent) else None


def predict_next_payday(dates: list[date]) -> date | None:
    """Return the next expected payday after the most recent salary booking."""
    pattern = detect_payday_pattern(dates)
    if not pattern:
        return None
    latest = max(dates)
    upcoming = sorted(
        _pattern_date(pattern, m.year, m.month)
        for m in (_add_months(latest.replace(day=1), n) for n in range(0, 3))
    )
    return next((d for d in upcoming if d > latest + timedelta(days=10)), None)


def describe_payday_pattern(pattern: tuple[Any, ...] | None, lang: str = "de") -> str | None:
    """Format a detected payday pattern for display in German or English."""
    if not pattern:
        return None
    kind, value = pattern[0], pattern[1]
    if kind == "day":
        backward = bool(pattern[2])
        if lang == "en":
            shift = "previous banking day" if backward else "next banking day"
            return f"On day {value} (if weekend/holiday: {shift})"
        shift = "schon am Bankarbeitstag davor" if backward else "erst am Bankarbeitstag danach"
        return f"am {value}. – fällt der auf ein Wochenende oder einen Feiertag, {shift}"
    if kind == "last":
        de_ord = ("", "zweit", "dritt", "viert", "fünft")[value]
        en_ord = ("last", "2nd-last", "3rd-last", "4th-last", "5th-last")[value]
        return f"on the {en_ord} banking day" if lang == "en" else f"am {de_ord}letzten Bankarbeitstag"
    de_ord = ("ersten", "zweiten", "dritten", "vierten", "fünften")[value]
    en_ord = ("1st", "2nd", "3rd", "4th", "5th")[value]
    return f"on the {en_ord} banking day" if lang == "en" else f"am {de_ord} Bankarbeitstag"


def _parse_iso_date(val: Any) -> date | None:
    s = str(val or "")[:10]
    if len(s) != 10:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _is_salary_tx(tx: dict[str, Any]) -> bool:
    if str(tx.get("source") or "").lower() == "paperless_pending":
        return False
    amt = float(tx.get("amount") or 0.0)
    if amt < 250.0 or bool(tx.get("is_internal")):
        return False
    hay = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
    if any(m in hay for m in _SECURITIES_MARKERS):
        return False
    cat = str(tx.get("category") or "").lower()
    if cat in ("salary", "gehalt", "lohn / gehalt"):
        return True
    return any(kw in hay for kw in _SALARY_KEYWORDS)


def _fallback_cycle_bounds(ref: date, salary_day: int) -> tuple[date, date]:
    day = max(1, min(31, int(salary_day or 28)))
    this_month_payday = date(ref.year, ref.month, min(day, calendar.monthrange(ref.year, ref.month)[1]))
    if ref >= this_month_payday:
        nxt_m = _add_months(ref.replace(day=1), 1)
        nxt = date(nxt_m.year, nxt_m.month, min(day, calendar.monthrange(nxt_m.year, nxt_m.month)[1]))
        return this_month_payday, nxt
    prev_m = _add_months(ref.replace(day=1), -1)
    prev = date(prev_m.year, prev_m.month, min(day, calendar.monthrange(prev_m.year, prev_m.month)[1]))
    return prev, this_month_payday


def compute_payday_cycle_forecast(
    transactions: list[dict[str, Any]],
    subscriptions: list[dict[str, Any]],
    *,
    today: date | None = None,
    reimbursements: dict[str, Any] | None = None,
    excluded_tx_ids: set[str] | None = None,
    salary_day_fallback: int = 28,
) -> dict[str, Any]:
    """Compute salary-month Safe-to-Spend breakdown and 90-day discretionary pace forecast."""
    ref = today or date.today()
    ex_tx = excluded_tx_ids or set()
    reimb = reimbursements or {}

    salary_by_month: dict[str, tuple[date, float]] = {}
    for tx in transactions:
        tx_id = str(tx.get("id") or "")
        if tx_id in ex_tx or tx_id in reimb:
            continue
        if not _is_salary_tx(tx):
            continue
        dt = _parse_iso_date(tx.get("date"))
        if dt is None or dt > ref:
            continue
        amt = float(tx.get("amount") or 0.0)
        ym = dt.strftime("%Y-%m")
        prev = salary_by_month.get(ym)
        if prev is None or amt > prev[1]:
            salary_by_month[ym] = (dt, amt)

    salary_dates = sorted(v[0] for v in salary_by_month.values())
    pattern = detect_payday_pattern(salary_dates)
    predicted_next = predict_next_payday(salary_dates) if pattern else None

    if salary_dates and predicted_next:
        last_payday = salary_dates[-1]
        next_payday = predicted_next
        while next_payday <= ref:
            last_payday = next_payday
            next_payday = predict_next_payday([*salary_dates, last_payday]) or _add_months(last_payday, 1)
    else:
        last_payday, next_payday = _fallback_cycle_bounds(ref, salary_day_fallback)

    days_until_payday = max(1, (next_payday - ref).days)
    active_sub_keys = {
        str(s.get("merchant_key") or "")
        for s in subscriptions
        if s.get("is_active", True) and s.get("status", "confirmed") != "rejected"
    }

    income = 0.0
    contracts_paid = 0.0
    savings = 0.0
    other_spending = 0.0
    discretionary_90d = 0.0
    reimb_90d = 0.0
    cutoff_90d = ref - timedelta(days=90)

    for tx in transactions:
        tx_id = str(tx.get("id") or "")
        if tx_id in ex_tx or bool(tx.get("is_internal")):
            continue
        if str(tx.get("source") or "").lower() == "paperless_pending":
            continue
        dt = _parse_iso_date(tx.get("date"))
        if dt is None or dt > ref:
            continue
        amt = float(tx.get("amount") or 0.0)
        cat = str(tx.get("category") or "")
        hay = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
        if any(m in hay for m in _SECURITIES_MARKERS):
            continue
        mkey = normalize_merchant_key(tx)
        is_reimb = tx_id in reimb
        is_contract = mkey in active_sub_keys
        is_saving = cat in _SAVINGS_CATEGORIES

        if dt >= cutoff_90d:
            if amt < 0 and not is_contract and not is_saving:
                discretionary_90d += abs(amt)
            elif is_reimb and amt > 0:
                reimb_90d += amt

        if last_payday <= dt < next_payday:
            if is_reimb and amt > 0:
                other_spending -= amt
            elif amt >= 0:
                income += amt
            elif is_saving:
                savings += abs(amt)
            elif is_contract:
                contracts_paid += abs(amt)
            else:
                other_spending += abs(amt)

    contracts_upcoming = 0.0
    for sub in subscriptions:
        if not sub.get("is_active", True) or sub.get("status") in ("rejected", "cancelled"):
            continue
        cadence = str(sub.get("cadence") or "monthly")
        if cadence not in ("monthly", "four_weekly", "weekly", "biweekly"):
            continue
        if sub.get("already_charged_this_month"):
            continue
        amt = float(sub.get("effective_amount") or sub.get("amount") or 0.0)
        typical_day = int(sub.get("typical_day") or 15)
        due_this_cycle = ref.day <= typical_day <= next_payday.day or (
            ref.month != next_payday.month and (typical_day >= ref.day or typical_day < next_payday.day)
        )
        if due_this_cycle:
            contracts_upcoming += amt

    other_spending = max(0.0, other_spending)
    if income <= 0.0 and salary_by_month:
        recent_salaries = [v[1] for _, v in sorted(salary_by_month.items())[-3:]]
        income = float(median(recent_salaries))

    free_to_spend = round(income - contracts_paid - contracts_upcoming - savings - other_spending, 2)
    daily_pace_90d = round(max(0.0, discretionary_90d - reimb_90d) / 90.0, 2)
    projected_remaining = round(daily_pace_90d * days_until_payday, 2)
    projected_balance = round(free_to_spend - projected_remaining, 2)

    return {
        "detected_pattern": list(pattern) if pattern else None,
        "pattern_description_de": describe_payday_pattern(pattern, "de"),
        "pattern_description_en": describe_payday_pattern(pattern, "en"),
        "last_payday": last_payday.isoformat(),
        "next_payday": next_payday.isoformat(),
        "days_until_payday": days_until_payday,
        "income": round(income, 2),
        "contracts_paid": round(contracts_paid, 2),
        "contracts_upcoming": round(contracts_upcoming, 2),
        "savings": round(savings, 2),
        "other_spending": round(other_spending, 2),
        "free_to_spend": free_to_spend,
        "daily_pace_90d": daily_pace_90d,
        "projected_discretionary_remaining": projected_remaining,
        "projected_balance_at_payday": projected_balance,
    }
