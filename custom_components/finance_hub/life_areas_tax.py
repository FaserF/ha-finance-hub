"""Life Areas (Bereiche) cost grouping and yearly Tax List (Steuern) summary."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date
from typing import Any

from .smart_recurring import normalize_merchant_key

LIFE_AREA_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "preset_housing",
        "name": "Wohnung",
        "emoji": "🏡",
        "categories": ("Housing", "Utilities", "Miete", "Strom", "Internet & Telefon"),
        "keywords": ("miete", "rundfunk", "beitragsservice", "hausrat", "wohngebäude", "strom", "gas", "gez"),
    },
    {
        "id": "preset_car",
        "name": "Auto",
        "emoji": "🚗",
        "categories": ("Auto", "Transport", "Tanken", "Mobility"),
        "keywords": ("kfz", "kraftfahrt", "adac", "autoversich", "tüv", "tank", "teilauto"),
    },
    {
        "id": "preset_health",
        "name": "Gesundheit",
        "emoji": "💊",
        "categories": ("Health", "Gesundheit", "Fitness"),
        "keywords": ("krankenkasse", "krankenversich", "zahn", "auslandskranken", "fitness", "apotheke"),
    },
)

_TAX_DONATION_KW = ("spende", "donation", "unicef", "greenpeace", "amnesty", "ärzte ohne grenzen", "wikimedia", "nabu", "wwf", "campact", "welthungerhilfe", "medico")
_TAX_MEMBER_KW = ("mitglied", "verein", "gewerkschaft", "ver.di", "ig metall", "verband", "membership")
_TAX_INSURANCE_CATS = frozenset({"insurance", "versicherung", "versicherungen"})
_TAX_AUTHORITY_KW = ("finanzamt", "bundeskasse", "steuerzahlung", "lohnsteuer", "einkommensteuer", "steuererstattung", "tax refund", "steuer ")
_SAVINGS_CATS = frozenset({"Investments", "Savings", "Sparen"})


def _add_months(d: date, months: int) -> date:
    total = (d.year * 12 + d.month - 1) + months
    y, m_idx = divmod(total, 12)
    m = m_idx + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _parse_iso(val: Any) -> date | None:
    s = str(val or "")[:10]
    if len(s) != 10:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _build_preset_suggestions(
    areas: list[dict[str, Any]],
    contracts: list[dict[str, Any]],
    available_cats: set[str],
) -> list[dict[str, Any]]:
    existing_names = {str(a.get("name") or "").strip().lower() for a in areas}
    suggestions: list[dict[str, Any]] = []
    for preset in LIFE_AREA_PRESETS:
        if preset["name"].lower() in existing_names:
            continue
        cats = [c for c in preset["categories"] if c in available_cats]
        ckeys = [
            str(c.get("merchant_key") or "")
            for c in contracts
            if c.get("status") != "rejected"
            and any(kw in str(c.get("name") or "").lower() for kw in preset["keywords"])
        ]
        if cats or ckeys:
            suggestions.append(
                {
                    "id": preset["id"],
                    "name": preset["name"],
                    "emoji": preset["emoji"],
                    "categories": cats,
                    "contract_keys": ckeys,
                }
            )
    return suggestions


def compute_life_areas(
    transactions: list[dict[str, Any]],
    contracts: list[dict[str, Any]],
    life_areas_cfg: list[dict[str, Any]] | None = None,
    *,
    months: int = 6,
    today: date | None = None,
) -> dict[str, Any]:
    """Compute monthly averages, 12m bar history, fixed share, and breakdown per life area."""
    ref = today or date.today()
    cur_start = ref.replace(day=1)
    window_start = _add_months(cur_start, -months)
    history_months = [_add_months(cur_start, -i).strftime("%Y-%m") for i in range(11, -1, -1)]
    window_set = {_add_months(cur_start, -i).strftime("%Y-%m") for i in range(months, 0, -1)}

    contract_by_key = {
        str(c.get("merchant_key") or "").lower(): c
        for c in contracts
        if c.get("status") != "rejected" and c.get("merchant_key")
    }
    available_cats = {str(tx.get("category") or "") for tx in transactions if tx.get("category")}
    areas_cfg = list(life_areas_cfg or [])
    results: list[dict[str, Any]] = []

    for area in areas_cfg:
        cats = {str(c) for c in (area.get("categories") or [])}
        ckeys = {str(k).strip().lower() for k in (area.get("contract_keys") or [])}
        by_month: dict[str, float] = dict.fromkeys(history_months, 0.0)
        items: dict[str, dict[str, Any]] = {}
        months_with_data: set[str] = set()

        for tx in transactions:
            if bool(tx.get("is_internal")):
                continue
            dt = _parse_iso(tx.get("date"))
            if dt is None:
                continue
            cat = str(tx.get("category") or "Other")
            if cat in _SAVINGS_CATS:
                continue
            mkey = normalize_merchant_key(tx)
            if cat not in cats and mkey not in ckeys:
                continue
            ym = dt.strftime("%Y-%m")
            cost = -float(tx.get("amount") or 0.0)  # expense positive, category income reduces cost
            if ym in by_month:
                by_month[ym] += cost
            if window_start <= dt < cur_start:
                months_with_data.add(ym)
                is_contract = mkey in contract_by_key
                bucket_key = f"c:{mkey}" if is_contract else f"k:{cat}"
                label = (
                    str(contract_by_key[mkey].get("name") or mkey.title())
                    if is_contract
                    else cat
                )
                row = items.setdefault(
                    bucket_key,
                    {"kind": "contract" if is_contract else "category", "name": label, "total": 0.0, "count": 0},
                )
                row["total"] += cost
                row["count"] += 1

        divisor = max(1, len(months_with_data & window_set) or months)
        window_total = sum(by_month[ym] for ym in window_set if ym in by_month)
        fixed_monthly = sum(
            float(c.get("effective_monthly_cost") or 0.0)
            for mk, c in contract_by_key.items()
            if c.get("is_active", True) and (mk in ckeys or str(c.get("category") or "") in cats)
        )
        breakdown = sorted(
            (
                {**v, "total": round(v["total"], 2), "monthly_avg": round(v["total"] / divisor, 2)}
                for v in items.values()
                if abs(v["total"]) >= 0.01
            ),
            key=lambda x: x["monthly_avg"],
            reverse=True,
        )
        results.append(
            {
                "id": str(area.get("id") or area.get("name")),
                "name": str(area.get("name") or "Area"),
                "emoji": str(area.get("emoji") or "📌"),
                "categories": sorted(cats),
                "contract_keys": sorted(ckeys),
                "window_months": months,
                "monthly_avg": round(window_total / divisor, 2),
                "annual_estimate": round((window_total / divisor) * 12.0, 2),
                "fixed_monthly": round(fixed_monthly, 2),
                "months": [{"month": ym, "amount": round(by_month[ym], 2)} for ym in history_months],
                "breakdown": breakdown,
            }
        )

    return {
        "areas": results,
        "presets": _build_preset_suggestions(areas_cfg, contracts, available_cats),
        "window_months": months,
    }


def _classify_tax_group(tx: dict[str, Any]) -> str | None:
    cat = str(tx.get("category") or "").strip().lower()
    hay = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
    if any(kw in hay for kw in _TAX_AUTHORITY_KW):
        return "tax_payments"
    if cat in ("donations", "spenden") or any(kw in hay for kw in _TAX_DONATION_KW):
        return "donations"
    if cat in ("membership", "mitgliedschaft") or any(kw in hay for kw in _TAX_MEMBER_KW):
        return "memberships"
    if cat in _TAX_INSURANCE_CATS:
        return "insurances"
    return None


def compute_tax_summary(
    transactions: list[dict[str, Any]],
    contracts: list[dict[str, Any]],
    tax_overrides: dict[str, str] | None = None,
    *,
    years: list[int] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Build yearly tax-relevant totals grouped by category and recipient (not tax advice)."""
    ref = today or date.today()
    target_years = years or [ref.year, ref.year - 1]
    overrides = tax_overrides or {}
    ins_keys = {
        str(c.get("merchant_key") or "").lower()
        for c in contracts
        if c.get("is_insurance") and c.get("status") != "rejected"
    }

    by_year: dict[str, dict[str, Any]] = {}
    for yr in target_years:
        groups: dict[str, dict[str, dict[str, Any]]] = {
            "donations": defaultdict(lambda: {"name": "", "total": 0.0, "count": 0, "tx_ids": []}),
            "memberships": defaultdict(lambda: {"name": "", "total": 0.0, "count": 0, "tx_ids": []}),
            "insurances": defaultdict(lambda: {"name": "", "total": 0.0, "count": 0, "tx_ids": []}),
            "tax_payments": defaultdict(lambda: {"name": "", "total": 0.0, "count": 0, "tx_ids": []}),
        }
        yr_str = str(yr)
        for tx in transactions:
            if bool(tx.get("is_internal")):
                continue
            ds = str(tx.get("date") or "")[:10]
            if not ds.startswith(yr_str):
                continue
            tid = str(tx.get("id") or "")
            mode = overrides.get(tid)
            if mode == "exclude":
                continue
            mkey = normalize_merchant_key(tx)
            group = _classify_tax_group(tx)
            if group is None and mkey in ins_keys:
                group = "insurances"
            if group is None and mode == "include":
                group = "tax_payments"
            if group is None:
                continue
            recipient = str(tx.get("applicant_name") or tx.get("purpose") or mkey.title())[:60]
            amt = float(tx.get("amount") or 0.0)
            entry = groups[group][mkey or recipient.lower()]
            entry["name"] = recipient
            entry["total"] = round(entry["total"] + (-amt if group != "tax_payments" else amt), 2)
            entry["count"] += 1
            if len(entry["tx_ids"]) < 12:
                entry["tx_ids"].append(tid)

        formatted: dict[str, Any] = {}
        for g_name, g_map in groups.items():
            items = sorted(g_map.values(), key=lambda x: abs(x["total"]), reverse=True)
            formatted[g_name] = {
                "total": round(sum(i["total"] for i in items), 2),
                "items": items,
            }
        by_year[yr_str] = formatted

    return {"years": [str(y) for y in target_years], "by_year": by_year}
