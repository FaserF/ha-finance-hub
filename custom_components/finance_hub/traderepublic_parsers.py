"""Payload parsing and mock data helpers for Trade Republic WebSocket client."""

from __future__ import annotations

import contextlib
from typing import Any


def build_mock_portfolio_data(interest_rate: float | None = None) -> dict[str, Any]:
    """Return high-fidelity mockup portfolio payload for test phone numbers."""
    rate = interest_rate if interest_rate is not None else 2.25
    rate_factor = rate / 100.0 if rate > 1.0 else rate
    cash = 1420.50
    return {
        "net_value": 15420.50,
        "initial_depot_value": 14000.00,
        "committed_cash": 0.00,
        "available_cash": cash,
        "invested_capital": 14000.00,
        "total_profit": 1420.50,
        "total_profit_percent": 10.15,
        "exemption_total": 1000.00,
        "exemption_used": 120.45,
        "savings_plans_count": 3,
        "holdings": [
            {"isin": "US88160R1014", "name": "Tesla Inc.", "value": 4500.0},
            {"isin": "US0378331005", "name": "Apple Inc.", "value": 9500.0},
        ],
        "card_status": "ACTIVE",
        "card_saveback_earned": 14.50,
        "card_saveback_limit": 15.00,
        "recent_transactions": [
            {
                "title": "Tesla Inc. Dividend",
                "subtitle": "Payout",
                "amount": 25.00,
                "timestamp": 1700000000,
            }
        ],
        "interest_rate": rate_factor * 100.0,
        "accrued_interest_daily": cash * (rate_factor / 365.0),
        "accrued_interest_monthly_est": cash * (rate_factor / 12.0),
    }


def apply_cash_payload(results: dict[str, Any], payload: Any) -> None:
    """Populate available cash, interest rate, and tax exemption fields."""
    target_obj = (
        payload[0] if isinstance(payload, list) and len(payload) > 0 else payload
    )
    if not isinstance(target_obj, dict):
        return
    results["available_cash"] = float(
        target_obj.get("amount") or target_obj.get("availableCash") or 0.0
    )
    api_rate = (
        target_obj.get("interestRate")
        or target_obj.get("rate")
        or target_obj.get("interest")
    )
    if api_rate is not None:
        with contextlib.suppress(ValueError, TypeError):
            results["api_interest_rate"] = float(api_rate)

    ex_total = (
        target_obj.get("availableTaxExemption")
        or target_obj.get("taxExemptionTotal")
        or target_obj.get("taxExemption")
        or target_obj.get("exemptionTotal")
    )
    if ex_total is not None:
        with contextlib.suppress(ValueError, TypeError):
            results["exemption_total"] = float(ex_total)

    ex_used = (
        target_obj.get("usedTaxExemption")
        or target_obj.get("taxExemptionUsed")
        or target_obj.get("exemptionUsed")
    )
    if ex_used is not None:
        with contextlib.suppress(ValueError, TypeError):
            results["exemption_used"] = float(ex_used)


def parse_timeline_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract normalized recent timeline items."""
    txs: list[dict[str, Any]] = []
    for item in (payload.get("items") or [])[:5]:
        amount_val = 0.0
        amount_obj = item.get("amount")
        if isinstance(amount_obj, dict):
            amount_val = float(amount_obj.get("value") or 0.0)
        txs.append(
            {
                "title": item.get("title"),
                "subtitle": item.get("subtitle"),
                "amount": amount_val,
                "timestamp": item.get("timestamp"),
            }
        )
    return txs


def parse_ticker_price(payload: dict[str, Any]) -> float | None:
    """Extract best numeric price from a Trade Republic ticker message."""

    def _parse_p(val: Any) -> float | None:
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, dict) and val.get("price") is not None:
            with contextlib.suppress(ValueError, TypeError):
                return float(val["price"])
        return None

    return (
        _parse_p(payload.get("last"))
        or _parse_p(payload.get("bid"))
        or _parse_p(payload.get("ask"))
        or _parse_p(payload.get("price"))
    )
