"""Portfolio breakdown, personal briefing, yield/tax, and security booking helpers."""

from __future__ import annotations

from typing import Any

from .analytics_rules import extract_counterparty_fallback


def build_personal_briefing(
    *,
    portfolio: dict[str, Any],
    analytics: dict[str, Any],
    smart_insights: dict[str, Any],
    available_income: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build up to 4 prioritized, calm, localizable briefing items (Finanzfluss/Finanzguru style)."""
    items: list[dict[str, Any]] = []

    hikes = analytics.get("price_hikes") or []
    if hikes:
        first = hikes[0]
        items.append(
            {
                "id": "price_hike",
                "tone": "warn",
                "key": "briefing_price_hike",
                "target_tab": "cashflow",
                "params": {
                    "count": len(hikes),
                    "name": str(first.get("name") or first.get("merchant") or "Abo"),
                    "pct": round(float(first.get("price_change_pct") or 0.0), 1),
                },
            }
        )

    runway = float(smart_insights.get("emergency_runway_months") or 0.0)
    if runway > 0:
        if runway >= 6.0:
            items.append(
                {
                    "id": "runway",
                    "tone": "pos",
                    "key": "briefing_runway_strong",
                    "target_tab": "banking",
                    "params": {"months": round(runway, 1)},
                }
            )
        elif runway >= 3.0:
            items.append(
                {
                    "id": "runway",
                    "tone": "info",
                    "key": "briefing_runway_healthy",
                    "target_tab": "banking",
                    "params": {
                        "months": round(runway, 1),
                        "gap": round(
                            float(smart_insights.get("runway_target_gap") or 0.0), 0
                        ),
                    },
                }
            )
        else:
            items.append(
                {
                    "id": "runway",
                    "tone": "warn",
                    "key": "briefing_runway_low",
                    "target_tab": "banking",
                    "params": {"months": round(runway, 1)},
                }
            )

    ecb_rate = float(portfolio.get("ecb_deposit_rate") or 0.0)
    giro_total = float(portfolio.get("girokonto_total") or 0.0)
    if ecb_rate >= 1.5 and giro_total >= 2500:
        potential = round(giro_total * (ecb_rate / 100.0), 0)
        items.append(
            {
                "id": "cash_yield",
                "tone": "info",
                "key": "briefing_idle_cash",
                "target_tab": "more",
                "params": {
                    "amount": round(giro_total, 0),
                    "potential": potential,
                    "rate": round(ecb_rate, 2),
                },
            }
        )

    upcoming_fixed = float(available_income.get("upcoming_fixed_costs") or 0.0)
    if upcoming_fixed > 0:
        items.append(
            {
                "id": "upcoming_fixed",
                "tone": "info",
                "key": "briefing_upcoming_fixed",
                "target_tab": "cashflow",
                "params": {"amount": round(upcoming_fixed, 0)},
            }
        )

    if smart_insights.get("concentration_warning"):
        items.append(
            {
                "id": "concentration",
                "tone": "warn",
                "key": "briefing_concentration",
                "target_tab": "portfolio",
                "params": {
                    "top1": round(float(smart_insights.get("top_1_pct") or 0.0), 1)
                },
            }
        )

    ex_rem = float(smart_insights.get("exemption_remaining") or 0.0)
    if ex_rem > 50 and len(items) < 4:
        items.append(
            {
                "id": "exemption",
                "tone": "info",
                "key": "briefing_exemption",
                "target_tab": "portfolio",
                "params": {"remaining": round(ex_rem, 0)},
            }
        )

    return items[:4]


def _norm_constituent(name: str) -> str:
    low = " ".join(name.lower().split())
    for suffix in (
        " inc.",
        " inc",
        " corp.",
        " corp",
        " plc",
        " ltd.",
        " ltd",
        " se",
        " ag",
        " nv",
        " class a",
        " class b",
        " class c",
    ):
        if low.endswith(suffix):
            low = low[: -len(suffix)].strip()
    return low


def compute_portfolio_breakdown(
    positions: list[dict[str, Any]],
    xray_cache: dict[str, Any],
) -> list[dict[str, Any]]:
    """Decompose ETFs/funds into constituent stocks and cumulate with direct holdings."""
    total_depot = sum(
        float(p.get("market_value") or p.get("value") or 0.0) for p in positions
    )
    if total_depot <= 0:
        return []

    buckets: dict[str, dict[str, Any]] = {}

    def _bucket(display_name: str) -> dict[str, Any]:
        key = _norm_constituent(display_name)
        if key not in buckets:
            buckets[key] = {
                "name": display_name,
                "direct_value": 0.0,
                "indirect_value": 0.0,
                "sources": [],
            }
        return buckets[key]

    for pos in positions:
        val = float(pos.get("market_value") or pos.get("value") or 0.0)
        if val <= 0:
            continue
        isin = str(pos.get("isin") or pos.get("id") or "").upper().strip()
        pos_name = str(pos.get("name") or isin or "Unknown")
        cls = str(pos.get("asset_class") or "").lower()
        cached = (xray_cache.get(isin) or {}).get("data") or {}
        top_holdings = cached.get("top_holdings") or []

        if cls == "etf" and top_holdings:
            allocated = 0.0
            for h in top_holdings:
                h_name = str(h.get("name") or "").strip()
                w = float(h.get("weight_pct") or 0.0)
                if not h_name or w <= 0:
                    continue
                part = val * (w / 100.0)
                allocated += part
                b = _bucket(h_name)
                b["indirect_value"] += part
                b["sources"].append(
                    {
                        "via": pos_name,
                        "kind": "etf",
                        "value": round(part, 2),
                        "weight_pct": round(w, 2),
                    }
                )
            rem = val - allocated
            if rem > 1.0:
                b = _bucket(f"{pos_name} (Rest)")
                b["indirect_value"] += rem
                b["sources"].append(
                    {
                        "via": pos_name,
                        "kind": "etf_rest",
                        "value": round(rem, 2),
                        "weight_pct": round(rem / val * 100.0, 2),
                    }
                )
        else:
            b = _bucket(pos_name)
            b["direct_value"] += val
            b["sources"].append(
                {
                    "via": pos.get("broker") or "Direct",
                    "kind": "direct",
                    "value": round(val, 2),
                    "weight_pct": 100.0,
                }
            )

    out: list[dict[str, Any]] = []
    for b in buckets.values():
        tot = b["direct_value"] + b["indirect_value"]
        out.append(
            {
                "name": b["name"],
                "direct_value": round(b["direct_value"], 2),
                "indirect_value": round(b["indirect_value"], 2),
                "total_value": round(tot, 2),
                "weight_pct": round((tot / total_depot) * 100.0, 2),
                "sources": sorted(b["sources"], key=lambda s: s["value"], reverse=True),
            }
        )
    out.sort(key=lambda x: x["total_value"], reverse=True)
    return out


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
            kw in text
            for kw in ("wertpapierverkauf", "wp.abrechnung verkauf", "tilgung")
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
        elif (
            "wp.abrechnung" in low or "wertpapierabrechnung" in low or "sparplan" in low
        ):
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
