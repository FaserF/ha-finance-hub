"""Finanzfluss-Plus parity analytics: benchmark, available income, goals, dividend/interest calendar, and real estate."""

from __future__ import annotations

import calendar
import math
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from .analytics import extract_counterparty_fallback

BENCHMARKS_ANNUAL_PCT: dict[str, float] = {
    "MSCI World (~8.5% p.a.)": 8.5,
    "S&P 500 (~10.0% p.a.)": 10.0,
    "DAX (~7.5% p.a.)": 7.5,
    "FTSE All-World (~8.0% p.a.)": 8.0,
}


def _compute_smart_insights(
    portfolio: dict[str, Any],
    analytics: dict[str, Any],
    now: datetime,
    days_in_month: int,
    cur_exp: float,
) -> dict[str, Any]:
    """Compute Emergency Fund Runway, HHI Concentration, 4% SWR / FIRE, Spend Pace, and Tax Shield."""
    total_cash = float(portfolio.get("total_cash") or 0.0)
    net_worth = float(portfolio.get("total_net_worth") or 0.0)
    monthly_exp = float(analytics.get("monthly_expenses") or 0.0)
    monthly_inc = float(analytics.get("monthly_income") or 0.0)
    monthly_save = max(0.0, monthly_inc - monthly_exp)

    runway_months = round(total_cash / monthly_exp, 1) if monthly_exp > 0 else 0.0
    runway_status = (
        "strong"
        if runway_months >= 6.0
        else ("healthy" if runway_months >= 3.0 else "critical")
    )
    runway_gap = (
        round(max(0.0, (6.0 * monthly_exp) - total_cash), 2) if monthly_exp > 0 else 0.0
    )

    # HHI & Top-1 / Top-3 concentration
    positions = [
        float(p.get("market_value") or 0.0)
        for p in (portfolio.get("all_positions") or [])
        if float(p.get("market_value") or 0.0) > 0
    ]
    pos_total = sum(positions)
    if pos_total > 0 and positions:
        weights = sorted((v / pos_total for v in positions), reverse=True)
        hhi = sum(w * w for w in weights)
        effective_holdings = round(1.0 / hhi, 1) if hhi > 0 else 0.0
        top_1_pct = round(weights[0] * 100.0, 1)
        top_3_pct = round(sum(weights[:3]) * 100.0, 1)
    else:
        hhi = 0.0
        effective_holdings = 0.0
        top_1_pct = 0.0
        top_3_pct = 0.0

    # 4% SWR & FIRE estimate (5% real return)
    swr_4pct_monthly = round((max(0.0, net_worth) * 0.04) / 12.0, 2)
    fire_target = round(monthly_exp * 12.0 * 25.0, 2) if monthly_exp > 0 else 0.0
    fire_progress_pct = (
        round(min(100.0, (net_worth / fire_target) * 100.0), 1)
        if fire_target > 0
        else 0.0
    )
    years_to_fi: float | None = None
    if fire_target > 0:
        if net_worth >= fire_target:
            years_to_fi = 0.0
        elif monthly_save > 0 or net_worth > 0:
            r = 0.05 / 12.0
            bal = max(0.0, net_worth)
            months = 0
            while bal < fire_target and months < 600:
                bal = bal * (1.0 + r) + monthly_save
                months += 1
            if bal >= fire_target:
                years_to_fi = round(months / 12.0, 1)

    # Month-to-date spend pace
    mtd_projected = round((cur_exp / max(1, now.day)) * days_in_month, 2)
    pace_delta_pct = (
        round(((mtd_projected - monthly_exp) / monthly_exp) * 100.0, 1)
        if monthly_exp > 0
        else 0.0
    )

    # Freistellungsauftrag / German Abgeltungsteuer shield (26.375% incl. SolZ)
    ex_limit = float(portfolio.get("exemption_order_limit") or 0.0)
    ex_used = float(portfolio.get("exemption_order_used") or 0.0)
    ex_rem = round(max(0.0, ex_limit - ex_used), 2)
    ex_util_pct = (
        round(min(100.0, (ex_used / ex_limit) * 100.0), 1) if ex_limit > 0 else 0.0
    )
    est_tax_saved = round(ex_used * 0.26375, 2)

    return {
        "emergency_runway_months": runway_months,
        "runway_status": runway_status,
        "runway_target_gap": runway_gap,
        "hhi": round(hhi, 4),
        "effective_holdings": effective_holdings,
        "top_1_pct": top_1_pct,
        "top_3_pct": top_3_pct,
        "concentration_warning": top_1_pct > 15.0 or top_3_pct > 45.0,
        "swr_4pct_monthly": swr_4pct_monthly,
        "fire_target": fire_target,
        "fire_progress_pct": fire_progress_pct,
        "years_to_fi": years_to_fi,
        "mtd_projected_expenses": mtd_projected,
        "spend_pace_delta_pct": pace_delta_pct,
        "exemption_remaining": ex_rem,
        "exemption_utilization_pct": ex_util_pct,
        "estimated_tax_saved": est_tax_saved,
        "math_e": round(math.e, 4),
    }


def compute_plus_analytics(
    *,
    portfolio: dict[str, Any],
    analytics: dict[str, Any],
    xray: dict[str, Any],
    transactions: list[dict[str, Any]],
    manual_accounts: dict[str, dict[str, Any]],
    goals: list[dict[str, Any]],
    snapshots: list[dict[str, Any]],
    safe_to_spend_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute Finanzguru forecast Safe-to-Spend, benchmarks, calendar, goals, real estate, and briefing."""
    from statistics import median

    now = datetime.now(UTC)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    days_remaining = max(1, days_in_month - now.day + 1)

    cur_inc = float(analytics.get("current_month_income") or 0.0)
    cur_exp = float(analytics.get("current_month_expenses") or 0.0)
    cfg = safe_to_spend_config or {}
    override_raw = cfg.get("monthly_income_override")
    override_inc = (
        float(override_raw)
        if override_raw is not None and float(override_raw) > 0
        else None
    )
    salary_day = int(cfg.get("salary_day") or 28)

    # Finanzguru forecast: expected monthly income (override > median completed months > 30d income)
    income_source = "received"
    if override_inc is not None:
        expected_income = max(override_inc, cur_inc)
        income_source = "configured"
    else:
        cur_ym = now.strftime("%Y-%m")
        hist_incomes = [
            float(m.get("income") or 0.0)
            for m in (analytics.get("monthly_series") or [])
            if str(m.get("month") or "") < cur_ym and float(m.get("income") or 0.0) > 0
        ][-6:]
        if hist_incomes:
            med_raw = median(hist_incomes)
            # Exclude extreme one-off spikes (>2.2x median)
            clean_incomes = [v for v in hist_incomes if v <= med_raw * 2.2]
            expected_base = median(clean_incomes) if clean_incomes else med_raw
            income_source = "median_forecast"
        else:
            expected_base = float(analytics.get("monthly_income") or 0.0)
            income_source = "rolling_30d"
        expected_income = max(expected_base, cur_inc)

    upcoming_fixed = float(analytics.get("upcoming_fixed_this_month") or 0.0)
    fixed_monthly_total = float(
        analytics.get("monthly_fixed_total")
        or analytics.get("subscriptions_monthly_cost")
        or 0.0
    )
    avail_to_month_end = round(expected_income - cur_exp - upcoming_fixed, 2)
    daily_budget = round(avail_to_month_end / days_remaining, 2)

    # Benchmark comparison scaled to snapshot span
    perf = xray.get("performance") or xray.get("performance_risk") or {}
    port_ret = float(perf.get("twror_pct") or 0.0)
    span_days = 365
    if len(snapshots) >= 2:
        try:
            d0 = datetime.fromisoformat(str(snapshots[0].get("date", ""))[:10])
            d1 = datetime.fromisoformat(str(snapshots[-1].get("date", ""))[:10])
            span_days = max(1, (d1 - d0).days)
        except ValueError:
            span_days = 365
    benchmarks = [
        {
            "name": name,
            "annual_pct": ann,
            "period_pct": round(ann * (span_days / 365.0), 2),
            "alpha_pct": round(port_ret - (ann * (span_days / 365.0)), 2),
        }
        for name, ann in BENCHMARKS_ANNUAL_PCT.items()
    ]

    # Dividend & Interest Calendar (received by month + projected next 12m)
    div_by_month: dict[str, float] = defaultdict(float)
    int_by_month: dict[str, float] = defaultdict(float)
    received_divs = 0.0
    received_ints = 0.0
    for tx in transactions:
        ym = str(tx.get("date") or "")[:7]
        amt = float(tx.get("amount") or 0.0)
        if amt <= 0 or len(ym) != 7:
            continue
        txt = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
        if any(k in txt for k in ("zins/dividende", "dividende", "ausschüttung")):
            div_by_month[ym] += amt
            received_divs += amt
        elif any(
            k in txt
            for k in ("zinsgutschrift", "habenzinsen", "tagesgeldzins", "zinsen")
        ):
            int_by_month[ym] += amt
            received_ints += amt

    total_depot = float(portfolio.get("total_depot") or 0.0)
    exp_annual_int = float(portfolio.get("expected_annual_interest") or 0.0)
    exp_monthly_int = round(exp_annual_int / 12.0, 2)
    div_yield_pct = (
        round((received_divs / total_depot * 100.0), 2) if total_depot > 0 else 0.0
    )

    # Real estate objects from manual_accounts
    real_estate: list[dict[str, Any]] = []
    for acc in manual_accounts.values():
        if str(acc.get("type") or "").lower() != "real_estate":
            continue
        cur_val = float(acc.get("balance") or 0.0)
        purchase = float(acc.get("purchase_price") or cur_val)
        mortgage = float(acc.get("mortgage") or 0.0)
        pnl = round(cur_val - purchase, 2)
        pnl_pct = round((pnl / purchase * 100.0), 2) if purchase > 0 else 0.0
        real_estate.append(
            {
                "id": str(acc.get("id") or acc.get("name") or "property"),
                "name": str(acc.get("name") or "Immobilie"),
                "current_value": round(cur_val, 2),
                "purchase_price": round(purchase, 2),
                "mortgage": round(mortgage, 2),
                "equity": round(cur_val - mortgage, 2),
                "pnl": pnl,
                "pnl_pct": pnl_pct,
            }
        )

    # Financial goals progress
    net_worth = float(portfolio.get("total_net_worth") or 0.0)
    enriched_goals: list[dict[str, Any]] = []
    for g in goals:
        target = float(g.get("target_amount") or 0.0)
        current = float(
            g.get("current_amount")
            if g.get("current_amount") is not None
            else net_worth
        )
        pct = round(min(100.0, (current / target * 100.0)), 1) if target > 0 else 0.0
        enriched_goals.append(
            {
                **g,
                "current_amount": round(current, 2),
                "target_amount": round(target, 2),
                "progress_pct": pct,
                "remaining": round(max(0.0, target - current), 2),
            }
        )

    smart_insights = _compute_smart_insights(
        portfolio, analytics, now, days_in_month, cur_exp
    )
    available_income_payload = {
        "income_month": round(expected_income, 2),
        "expected_income": round(expected_income, 2),
        "income_received": round(cur_inc, 2),
        "expenses_month": round(cur_exp, 2),
        "upcoming_fixed_costs": round(upcoming_fixed, 2),
        "fixed_costs_monthly_total": round(fixed_monthly_total, 2),
        "available_to_month_end": avail_to_month_end,
        "days_remaining": days_remaining,
        "daily_budget": daily_budget,
        "salary_day": salary_day,
        "monthly_income_override": override_inc,
        "income_source": income_source,
    }
    return {
        "available_income": available_income_payload,
        "benchmarks": benchmarks,
        "dividend_interest_calendar": {
            "received_dividends_total": round(received_divs, 2),
            "received_interest_total": round(received_ints, 2),
            "dividend_yield_pct": div_yield_pct,
            "expected_annual_interest": round(exp_annual_int, 2),
            "expected_monthly_interest": exp_monthly_int,
            "dividends_by_month": {
                k: round(v, 2) for k, v in sorted(div_by_month.items())[-12:]
            },
            "interest_by_month": {
                k: round(v, 2) for k, v in sorted(int_by_month.items())[-12:]
            },
        },
        "real_estate": real_estate,
        "goals": enriched_goals,
        "smart_insights": smart_insights,
        "personal_briefing": build_personal_briefing(
            portfolio=portfolio,
            analytics=analytics,
            smart_insights=smart_insights,
            available_income=available_income_payload,
        ),
    }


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
