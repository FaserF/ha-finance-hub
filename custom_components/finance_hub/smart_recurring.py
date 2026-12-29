"""Intelligent category auto-learning, unified recurring detection, price-hike & annual amortization."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import datetime
from statistics import median
from typing import Any

_MERCHANT_PREFIX_RE = re.compile(
    r"^(?:visa|sepa|lastschrift|ec|kartenzahlung)\s+", re.IGNORECASE
)
_MERCHANT_CARD_SUFFIX_RE = re.compile(r"\*{2,}\d+\*?$")
_IBAN_PREFIX_RE = re.compile(r"^(?:DE\d{20}|[A-Z]{2}\d{2}\d{10,24})\s*")
_PAREN_NOTE_RE = re.compile(r"\s*\([^)]*\)")
_NON_SUBSCRIPTION_CATEGORIES = frozenset({"Groceries", "Dining"})
_EVERYDAY_CARD_KEYWORDS = (
    "bäcker",
    "backwerk",
    "kamps",
    "tankstelle",
    "aral",
    "shell",
    "esso",
    "totalenergies",
    "jet tank",
    "parkschein",
    "parkhaus",
    "kiosk",
    "späti",
    "fahrschein",
)


def normalize_merchant_key(tx: dict[str, Any]) -> str:
    """Normalize merchant/counterparty name for cross-source grouping & learning."""
    raw = str(tx.get("display_name") or tx.get("applicant_name") or "").strip()
    raw = _IBAN_PREFIX_RE.sub("", raw).strip()
    if not raw:
        raw = str(tx.get("purpose") or "").strip()[:36]
    norm = _PAREN_NOTE_RE.sub("", raw).strip().lower()
    norm = " ".join(norm.split())
    norm = _MERCHANT_PREFIX_RE.sub("", norm).strip()
    norm = _MERCHANT_CARD_SUFFIX_RE.sub("", norm).strip()
    return norm


def infer_merchant_categories(
    transactions: list[dict[str, Any]],
    categorize_fn: Callable[[dict[str, Any]], str],
) -> dict[str, str]:
    """Learn dominant non-generic category per normalized merchant from history."""
    votes: dict[str, Counter[str]] = defaultdict(Counter)
    for tx in transactions:
        cat = categorize_fn(tx)
        if cat in ("Other", "Other Income", "Internal", ""):
            continue
        key = normalize_merchant_key(tx)
        if len(key) >= 3:
            votes[key][cat] += 1
    return {k: cnt.most_common(1)[0][0] for k, cnt in votes.items() if cnt}


def _detect_cadence(
    avg_interval: float, dates: list[datetime] | None = None
) -> tuple[str, float] | None:
    if 5 <= avg_interval <= 9:
        return "weekly", 52.0 / 12.0
    if 12 <= avg_interval <= 16:
        return "biweekly", 26.0 / 12.0
    if 26 <= avg_interval <= 30 and dates and len(dates) >= 3:
        intervals = [(dates[i] - dates[i - 1]).days for i in range(1, len(dates))]
        dom_spread = len({d.day for d in dates[-4:]})
        if dom_spread >= 3 and sum(1 for iv in intervals if 26 <= iv <= 30) >= max(
            2, len(intervals) - 1
        ):
            return "four_weekly", 13.0 / 12.0
    if 25 <= avg_interval <= 35:
        return "monthly", 1.0
    if 55 <= avg_interval <= 66:
        return "bimonthly", 0.5
    if 80 <= avg_interval <= 100:
        return "quarterly", 1.0 / 3.0
    if 170 <= avg_interval <= 195:
        return "semiannual", 1.0 / 6.0
    if 350 <= avg_interval <= 380:
        return "yearly", 1.0 / 12.0
    return None


def _cluster_entries(
    raw_entries: list[tuple[datetime, float, dict[str, Any]]],
) -> list[list[tuple[datetime, float, dict[str, Any]]]]:
    """Split concurrent policies/subscriptions under one merchant or SEPA mandate."""
    has_same_day = any(
        raw_entries[i][0] == raw_entries[i - 1][0] for i in range(1, len(raw_entries))
    )
    distinct_clusters: list[list[tuple[datetime, float, dict[str, Any]]]] = []
    for entry in raw_entries:
        placed = False
        for cl in distinct_clusters:
            mean_a = sum(c[1] for c in cl) / len(cl)
            if mean_a > 0 and abs(entry[1] - mean_a) / mean_a <= 0.15:
                cl.append(entry)
                placed = True
                break
        if not placed:
            distinct_clusters.append([entry])
    valid_multi = [c for c in distinct_clusters if len(c) >= 2]
    if has_same_day or len(valid_multi) >= 2:
        return valid_multi
    return [raw_entries]


def _is_everyday_card_merchant(norm_merchant: str, entries: list[tuple[datetime, float, dict[str, Any]]]) -> bool:
    """Skip recurring everyday card purchases (bakeries, fuel, parking) unless confirmed."""
    if not any(kw in norm_merchant for kw in _EVERYDAY_CARD_KEYWORDS):
        return False
    has_mandate = any(
        str(e[2].get("creditor_id") or e[2].get("mandate_id") or "").strip()
        for e in entries
    )
    return not has_mandate


def detect_smart_subscriptions(
    transactions: list[dict[str, Any]],
    own_ibans: set[str],
    *,
    is_internal_fn: Callable[[dict[str, Any], set[str]], bool],
    categorize_fn: Callable[[dict[str, Any]], str],
    amortize_annual: bool = False,
) -> list[dict[str, Any]]:
    """Detect recurring payments across all cadences and flag price hikes (Preisanstieg)."""
    grouped: dict[str, list[tuple[datetime, float, dict[str, Any]]]] = defaultdict(list)
    for tx in transactions:
        amount = float(tx.get("amount") or 0.0)
        if amount >= 0 or is_internal_fn(tx, own_ibans):
            continue
        if categorize_fn(tx) in _NON_SUBSCRIPTION_CATEGORIES:
            continue
        key = normalize_merchant_key(tx)
        if not key:
            continue
        try:
            dt = datetime.strptime(str(tx.get("date") or "")[:10], "%Y-%m-%d")
        except ValueError:
            continue
        grouped[key].append((dt, abs(amount), tx))

    subscriptions: list[dict[str, Any]] = []
    for norm_merchant, raw_entries in grouped.items():
        if len(raw_entries) < 2:
            continue
        raw_entries.sort(key=lambda e: e[0])
        if _is_everyday_card_merchant(norm_merchant, raw_entries):
            continue
        sub_groups = _cluster_entries(raw_entries)

        for entries in sub_groups:
            if len(entries) < 2:
                continue
            dates = [e[0] for e in entries]
            amounts = [e[1] for e in entries]
            intervals = [
                (dates[i] - dates[i - 1]).days
                for i in range(1, len(dates))
                if (dates[i] - dates[i - 1]).days > 0
            ]
            if not intervals:
                continue
            # Use median interval to resist single delayed/duplicate bookings
            med_interval = median(intervals)
            cadence_info = _detect_cadence(med_interval, dates)
            if cadence_info is None:
                continue
            cadence, monthly_factor = cadence_info

            current_amt = amounts[-1]
            baseline_slice = amounts[:-2] if len(amounts) >= 5 else amounts[:-1]
            baseline_med = median(baseline_slice) if baseline_slice else current_amt
            baseline_stable = (
                len(baseline_slice) >= 2
                and baseline_med > 0
                and max(abs(a - baseline_med) / baseline_med for a in baseline_slice)
                <= 0.12
            ) or (cadence == "yearly" and len(baseline_slice) >= 1 and baseline_med > 0)

            price_hike = (
                baseline_stable
                and current_amt > baseline_med * 1.03
                and (current_amt - baseline_med) >= 0.50
            )

            # If not a price hike and variance is huge (>35%), skip irregular merchants
            if not price_hike and baseline_med > 0:
                max_dev = max(abs(a - baseline_med) / baseline_med for a in amounts)
                if max_dev > 0.35:
                    continue

            last_tx = entries[-1][2]
            raw_name = str(
                last_tx.get("display_name") or last_tx.get("applicant_name") or ""
            ).strip()
            clean_name = _PAREN_NOTE_RE.sub(
                "", _IBAN_PREFIX_RE.sub("", raw_name)
            ).strip()
            cat = categorize_fn(last_tx)
            if cat in ("Other", "Other Income"):
                cat = "Subscriptions"

            item: dict[str, Any] = {
                "name": clean_name or norm_merchant.title(),
                "merchant_key": norm_merchant,
                "cadence": cadence,
                "category": cat,
                "amount": round(current_amt, 2),
                "monthly_cost": round(current_amt * monthly_factor, 2),
                "occurrences": len(entries),
                "last_date": last_tx.get("date", ""),
                "amortized_monthly": bool(amortize_annual and cadence == "yearly"),
            }
            if price_hike:
                diff_eur = round(current_amt - baseline_med, 2)
                diff_pct = round((diff_eur / baseline_med) * 100.0, 1)
                item["price_alert"] = "price_hike"
                item["previous_amount"] = round(baseline_med, 2)
                item["price_change_eur"] = diff_eur
                item["price_change_pct"] = diff_pct
            subscriptions.append(item)

    subscriptions.sort(key=lambda s: s["monthly_cost"], reverse=True)
    return subscriptions


def apply_annual_amortization(
    monthly_buckets: dict[str, dict[str, float]],
    subscriptions: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
    own_ibans: set[str],
    is_internal_fn: Callable[[dict[str, Any], set[str]], bool],
) -> None:
    """Amortize yearly recurring debits across all 12 months of their billing year."""
    yearly_keys = {
        s["merchant_key"] for s in subscriptions if s.get("cadence") == "yearly"
    }
    if not yearly_keys:
        return
    for tx in transactions:
        amt = float(tx.get("amount") or 0.0)
        if amt >= 0 or is_internal_fn(tx, own_ibans):
            continue
        if normalize_merchant_key(tx) not in yearly_keys:
            continue
        ym = str(tx.get("date") or "")[:7]
        if len(ym) != 7 or ym not in monthly_buckets:
            continue
        year = ym[:4]
        full_amt = abs(amt)
        monthly_buckets[ym]["expenses"] = max(
            0.0, monthly_buckets[ym]["expenses"] - full_amt
        )
        share = full_amt / 12.0
        for m in range(1, 13):
            target_ym = f"{year}-{m:02d}"
            if target_ym in monthly_buckets:
                monthly_buckets[target_ym]["expenses"] += share
