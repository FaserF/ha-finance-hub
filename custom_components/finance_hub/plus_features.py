"""Finanzfluss-Plus parity analytics: benchmark, available income, goals, dividend/interest calendar, and real estate."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

BENCHMARKS_ANNUAL_PCT: dict[str, float] = {
    "MSCI World (~8.5% p.a.)": 8.5,
    "S&P 500 (~10.0% p.a.)": 10.0,
    "DAX (~7.5% p.a.)": 7.5,
    "FTSE All-World (~8.0% p.a.)": 8.0,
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
) -> dict[str, Any]:
    """Compute benchmark comparison, available income, dividend/interest calendar, goals, and real estate."""
    now = datetime.now(UTC)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    days_remaining = max(1, days_in_month - now.day + 1)

    cur_inc = float(analytics.get("current_month_income") or 0.0)
    cur_exp = float(analytics.get("current_month_expenses") or 0.0)
    if cur_inc <= 0:
        cur_inc = float(analytics.get("monthly_income") or 0.0)
    avail_to_month_end = round(cur_inc - cur_exp, 2)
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
        elif any(k in txt for k in ("zinsgutschrift", "habenzinsen", "tagesgeldzins", "zinsen")):
            int_by_month[ym] += amt
            received_ints += amt

    total_depot = float(portfolio.get("total_depot") or 0.0)
    exp_annual_int = float(portfolio.get("expected_annual_interest") or 0.0)
    exp_monthly_int = round(exp_annual_int / 12.0, 2)
    div_yield_pct = round((received_divs / total_depot * 100.0), 2) if total_depot > 0 else 0.0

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
        current = float(g.get("current_amount") if g.get("current_amount") is not None else net_worth)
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

    return {
        "available_income": {
            "income_month": round(cur_inc, 2),
            "expenses_month": round(cur_exp, 2),
            "available_to_month_end": avail_to_month_end,
            "days_remaining": days_remaining,
            "daily_budget": daily_budget,
        },
        "benchmarks": benchmarks,
        "dividend_interest_calendar": {
            "received_dividends_total": round(received_divs, 2),
            "received_interest_total": round(received_ints, 2),
            "dividend_yield_pct": div_yield_pct,
            "expected_annual_interest": round(exp_annual_int, 2),
            "expected_monthly_interest": exp_monthly_int,
            "dividends_by_month": {k: round(v, 2) for k, v in sorted(div_by_month.items())[-12:]},
            "interest_by_month": {k: round(v, 2) for k, v in sorted(int_by_month.items())[-12:]},
        },
        "real_estate": real_estate,
        "goals": enriched_goals,
    }
