"""Contract & insurance lifecycle enrichment: deadlines, splits, merges, and checklists."""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from difflib import SequenceMatcher
from statistics import median
from typing import Any

from .smart_recurring import _detect_cadence, normalize_merchant_key

CADENCE_MONTHLY_FACTOR: dict[str, float] = {
    "weekly": 52.0 / 12.0,
    "biweekly": 26.0 / 12.0,
    "four_weekly": 13.0 / 12.0,
    "monthly": 1.0,
    "bimonthly": 0.5,
    "quarterly": 1.0 / 3.0,
    "semiannual": 1.0 / 6.0,
    "yearly": 1.0 / 12.0,
}

COMMON_GERMAN_INSURANCES: tuple[dict[str, Any], ...] = (
    {"id": "liability", "label_de": "Privathaftpflicht", "label_en": "Personal Liability", "keywords": ("haftpflicht", "privathaft")},
    {"id": "household", "label_de": "Hausrat", "label_en": "Household Contents", "keywords": ("hausrat",)},
    {"id": "auto", "label_de": "Kfz-Versicherung", "label_en": "Car Insurance", "keywords": ("kfz", "kraftfahrt", "autoversich")},
    {"id": "disability", "label_de": "Berufsunfähigkeit", "label_en": "Disability Insurance", "keywords": ("berufsunfäh", "bu-", "bu ")},
    {"id": "legal", "label_de": "Rechtsschutz", "label_en": "Legal Protection", "keywords": ("rechtsschutz",)},
    {"id": "travel_health", "label_de": "Auslandsreisekranken", "label_en": "Travel Health", "keywords": ("auslandsreise", "reisekranken")},
    {"id": "dental", "label_de": "Zahnzusatz", "label_en": "Dental Supplemental", "keywords": ("zahnzusatz", "zahnversich")},
    {"id": "homeowner", "label_de": "Wohngebäude", "label_en": "Homeowner Building", "keywords": ("wohngebäude", "gebäudeversich")},
)

_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:gmbh|ag|se|kg|ohg|ug|inc|ltd|limited|llc|s\.?a\.?|co\.?)\b",
    re.IGNORECASE,
)
_INSURANCE_CATS = frozenset({"insurance", "versicherung", "versicherungen"})


def _add_months(d: date, months: int) -> date:
    total = (d.year * 12 + d.month - 1) + months
    year, month_idx = divmod(total, 12)
    month = month_idx + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def _parse_iso(val: Any) -> date | None:
    s = str(val or "")[:10]
    if len(s) != 10:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _clean_name_for_similarity(raw: str) -> str:
    txt = _LEGAL_SUFFIX_RE.sub("", str(raw or "").lower())
    txt = re.sub(r"[^a-z0-9äöüß]+", " ", txt).strip()
    return txt


def compute_name_similarity(a: str, b: str) -> float:
    """Normalized similarity ratio between two merchant/contract names."""
    ca, cb = _clean_name_for_similarity(a), _clean_name_for_similarity(b)
    if not ca or not cb:
        return 0.0
    if ca == cb:
        return 1.0
    return SequenceMatcher(None, ca, cb).ratio()


def compute_cancellation_deadline(
    meta: dict[str, Any], today: date
) -> tuple[date | None, int | None, str | None]:
    """Compute next last cancellation date, days remaining, and reminder level."""
    status = str(meta.get("status") or "suggested")
    if status == "cancelled":
        end_dt = _parse_iso(meta.get("contract_end_date"))
        return end_dt, ((end_dt - today).days if end_dt else None), None
    end_dt = _parse_iso(meta.get("contract_end_date"))
    notice_days = int(meta.get("notice_period_days") or 0)
    auto_renew = int(meta.get("auto_renew_months") or 0)
    term_months = int(meta.get("term_months") or 0)
    if end_dt is None and term_months > 0:
        start_dt = _parse_iso(meta.get("start_date"))
        if start_dt:
            end_dt = _add_months(start_dt, term_months)
    if end_dt is None:
        return None, None, None
    deadline = end_dt - timedelta(days=max(0, notice_days))
    if deadline < today and auto_renew > 0:
        guard = 0
        while deadline < today and guard < 24:
            end_dt = _add_months(end_dt, auto_renew)
            deadline = end_dt - timedelta(days=max(0, notice_days))
            guard += 1
    days_left = (deadline - today).days
    level: str | None = None
    if meta.get("remind_cancellation"):
        if days_left < 0:
            level = "overdue"
        elif days_left <= 1:
            level = "1d"
        elif days_left <= 7:
            level = "7d"
        elif days_left <= 30:
            level = "30d"
    return deadline, days_left, level


def _detect_rhythm_change(
    entries: list[tuple[date, float]], stored_cadence: str
) -> str | None:
    if len(entries) < 4:
        return None
    recent_dates = [e[0] for e in entries[-4:]]
    intervals = [
        (recent_dates[i] - recent_dates[i - 1]).days
        for i in range(1, len(recent_dates))
        if (recent_dates[i] - recent_dates[i - 1]).days > 0
    ]
    if len(intervals) < 3:
        return None
    # Convert to datetime list for _detect_cadence helper
    from datetime import datetime

    dts = [datetime(d.year, d.month, d.day) for d in recent_dates]
    detected = _detect_cadence(median(intervals), dts)
    if detected is None or detected[0] == stored_cadence:
        return None
    return detected[0]


def _is_overdue(last_date: date | None, cadence: str, today: date) -> bool:
    if last_date is None:
        return False
    limits = {
        "weekly": 14,
        "biweekly": 24,
        "four_weekly": 40,
        "monthly": 45,
        "bimonthly": 80,
        "quarterly": 115,
        "semiannual": 210,
        "yearly": 395,
    }
    return (today - last_date).days > limits.get(cadence, 45)


def _is_insurance(sub: dict[str, Any], meta: dict[str, Any]) -> bool:
    cat = str(sub.get("category") or "").strip().lower()
    return cat in _INSURANCE_CATS or bool(meta.get("insurance_meta"))


def _build_insurances_summary(contracts: list[dict[str, Any]]) -> dict[str, Any]:
    ins_items = [
        c
        for c in contracts
        if c.get("status") == "confirmed" and c.get("is_insurance")
    ]
    monthly_total = round(sum(float(c.get("effective_monthly_cost") or 0.0) for c in ins_items), 2)
    deadlines = sorted(
        (c["last_cancellation_date"] for c in ins_items if c.get("last_cancellation_date")),
    )
    by_managed: dict[str, list[dict[str, Any]]] = {}
    corpus_parts: list[str] = []
    for c in ins_items:
        imeta = c.get("insurance_meta") or {}
        via = str(imeta.get("managed_via") or "direct")
        by_managed.setdefault(via, []).append(c)
        corpus_parts.append(str(c.get("name") or "").lower())
        corpus_parts.extend(str(t).lower() for t in (imeta.get("types") or []))
    corpus = " ".join(corpus_parts)
    missing = [
        {"id": item["id"], "label_de": item["label_de"], "label_en": item["label_en"]}
        for item in COMMON_GERMAN_INSURANCES
        if not any(kw in corpus for kw in item["keywords"])
    ]
    return {
        "count": len(ins_items),
        "monthly_total": monthly_total,
        "annual_total": round(monthly_total * 12.0, 2),
        "nearest_cancellation_date": deadlines[0] if deadlines else None,
        "items": ins_items,
        "managed_groups": sorted(by_managed.keys()),
        "missing_checklist": missing,
    }


def enrich_contracts_lifecycle(
    subscriptions: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
    contracts_meta: dict[str, Any] | None = None,
    reimbursements: dict[str, Any] | None = None,
    today: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Enrich detected subscriptions with confirmation, split %, deadlines, merges, and insurances."""
    ref = today or date.today()
    meta_map = contracts_meta or {}
    reimb_map = reimbursements or {}
    cutoff_12m = ref - timedelta(days=365)

    txs_by_key: dict[str, list[tuple[date, float, dict[str, Any]]]] = {}
    for tx in transactions:
        amt = float(tx.get("amount") or 0.0)
        if amt >= 0 or bool(tx.get("is_internal")):
            continue
        dt = _parse_iso(tx.get("date"))
        if dt is None:
            continue
        mk = normalize_merchant_key(tx)
        if mk:
            txs_by_key.setdefault(mk, []).append((dt, abs(amt), tx))

    reimb_by_contract: dict[str, float] = {}
    reimb_12m_by_contract: dict[str, float] = {}
    reimb_tx_ids_by_contract: dict[str, list[str]] = {}
    for tx in transactions:
        tx_id = str(tx.get("id") or "")
        info = reimb_map.get(tx_id)
        if not isinstance(info, dict):
            continue
        ck = str(info.get("contract_key") or "").strip().lower()
        amt = abs(float(tx.get("amount") or 0.0))
        if not ck or amt <= 0:
            continue
        reimb_by_contract[ck] = reimb_by_contract.get(ck, 0.0) + amt
        reimb_tx_ids_by_contract.setdefault(ck, []).append(tx_id)
        dt = _parse_iso(tx.get("date"))
        if dt and dt >= cutoff_12m:
            reimb_12m_by_contract[ck] = reimb_12m_by_contract.get(ck, 0.0) + amt

    contracts: list[dict[str, Any]] = []
    known_keys: set[str] = set()
    for raw in subscriptions:
        mkey = str(raw.get("merchant_key") or "").strip().lower()
        if not mkey:
            continue
        meta = dict(meta_map.get(mkey) or {})
        status = str(meta.get("status") or "suggested")
        if status == "rejected":
            continue
        known_keys.add(mkey)
        aliases = [str(a).lower() for a in (meta.get("aliases") or []) if str(a).strip()]
        known_keys.update(aliases)

        entries = list(txs_by_key.get(mkey, []))
        for al in aliases:
            entries.extend(txs_by_key.get(al, []))
        entries.sort(key=lambda e: e[0])

        base_cadence = str(meta.get("manual_cadence") or raw.get("cadence") or "monthly")
        factor = CADENCE_MONTHLY_FACTOR.get(base_cadence, 1.0)
        base_amount = float(meta["manual_amount"]) if meta.get("manual_amount") is not None else float(raw.get("amount") or 0.0)
        share_pct = max(0.0, min(100.0, float(meta.get("share_pct", 100.0))))
        share_ratio = share_pct / 100.0

        gross_12m = sum(e[1] for e in entries if e[0] >= cutoff_12m)
        paid_12m_net = round(max(0.0, gross_12m - reimb_12m_by_contract.get(mkey, 0.0)) * share_ratio, 2)
        net_latest = round(max(0.0, base_amount - reimb_by_contract.get(mkey, 0.0)) if reimb_by_contract.get(mkey) else base_amount, 2)
        effective_amount = round(net_latest * share_ratio, 2)
        effective_monthly = round(effective_amount * factor, 2)

        end_dt = _parse_iso(meta.get("contract_end_date"))
        is_ended = status == "cancelled" and end_dt is not None and ref > end_dt
        deadline, days_left, reminder_level = compute_cancellation_deadline(meta, ref)
        rhythm_suggestion = _detect_rhythm_change(entries, base_cadence) if status == "confirmed" else None

        enriched: dict[str, Any] = {
            **raw,
            "merchant_key": mkey,
            "status": status,
            "cadence": base_cadence,
            "manual_cadence": meta.get("manual_cadence"),
            "manual_amount": meta.get("manual_amount"),
            "share_pct": share_pct,
            "effective_amount": effective_amount,
            "effective_monthly_cost": 0.0 if is_ended else effective_monthly,
            "effective_annual_cost": 0.0 if is_ended else round(effective_monthly * 12.0, 2),
            "paid_12m_net": paid_12m_net,
            "reimbursement_tx_ids": reimb_tx_ids_by_contract.get(mkey, []),
            "is_active": False if is_ended else bool(raw.get("is_active", True)),
            "contract_end_date": end_dt.isoformat() if end_dt else None,
            "term_months": meta.get("term_months"),
            "notice_period_days": meta.get("notice_period_days"),
            "auto_renew_months": meta.get("auto_renew_months"),
            "contract_number": meta.get("contract_number") or "",
            "notes": meta.get("notes") or "",
            "remind_cancellation": bool(meta.get("remind_cancellation", False)),
            "last_cancellation_date": deadline.isoformat() if deadline else None,
            "days_until_cancellation": days_left,
            "cancellation_reminder_level": reminder_level,
            "rhythm_change_suggestion": rhythm_suggestion,
            "aliases": aliases,
            "is_insurance": _is_insurance(raw, meta),
            "insurance_meta": dict(meta.get("insurance_meta") or {}),
        }
        contracts.append(enriched)

    # Fuzzy "Is this the same contract?" candidates for overdue confirmed contracts
    merge_candidates: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    recent_cutoff = ref - timedelta(days=90)
    for c in contracts:
        if c["status"] != "confirmed":
            continue
        last_dt = _parse_iso(c.get("last_date"))
        if not _is_overdue(last_dt, c["cadence"], ref):
            continue
        base_amt = float(c.get("amount") or 0.0)
        rejected_aliases = {str(x).lower() for x in (meta_map.get(c["merchant_key"], {}).get("rejected_aliases") or [])}
        for cand_key, cand_entries in txs_by_key.items():
            if cand_key in known_keys or cand_key in rejected_aliases:
                continue
            pair = (c["merchant_key"], cand_key)
            if pair in seen_pairs:
                continue
            latest_dt, latest_amt, latest_tx = cand_entries[-1]
            if latest_dt < recent_cutoff or (last_dt and latest_dt <= last_dt):
                continue
            if base_amt > 0 and abs(latest_amt - base_amt) / base_amt > 0.25:
                continue
            sim = compute_name_similarity(c["name"], str(latest_tx.get("applicant_name") or cand_key))
            iban_match = bool(c.get("iban") and latest_tx.get("iban") and c["iban"] == latest_tx["iban"])
            if iban_match or sim >= 0.72:
                seen_pairs.add(pair)
                merge_candidates.append(
                    {
                        "contract_key": c["merchant_key"],
                        "contract_name": c["name"],
                        "candidate_key": cand_key,
                        "candidate_name": str(latest_tx.get("applicant_name") or cand_key.title()),
                        "candidate_amount": round(latest_amt, 2),
                        "candidate_date": latest_dt.isoformat(),
                        "similarity": round(sim, 2),
                        "reason": "iban" if iban_match else "name_and_amount",
                    }
                )

    return contracts, merge_candidates, _build_insurances_summary(contracts)
