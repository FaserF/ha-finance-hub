"""Payload parsing helpers for Trade Republic WebSocket client."""

from __future__ import annotations

import contextlib
from typing import Any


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
    """Extract normalized recent timeline items (up to 50 for PSD2 cross-enrichment)."""
    txs: list[dict[str, Any]] = []
    for item in (payload.get("items") or [])[:50]:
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


def build_tr_holding(
    pos: dict[str, Any],
    *,
    isin: str,
    name: str,
    net_size: float,
    average_buy_in: float,
    pos_value: float,
    pos_invested: float,
    prices: dict[str, float],
    prev_closes: dict[str, float],
) -> dict[str, Any]:
    """Build normalized holding dict with qty, live price, total PnL, and daily PnL."""
    cur_px = prices.get(isin) or (
        (pos_value / net_size) if net_size > 0 else average_buy_in
    )
    pnl_val = pos_value - pos_invested
    pnl_pct = (pnl_val / pos_invested * 100.0) if pos_invested > 0 else 0.0
    prev_c = prev_closes.get(isin)
    daily_pnl = (
        (cur_px - prev_c) * net_size
        if (prev_c and prev_c > 0 and net_size > 0)
        else 0.0
    )
    daily_pct = (
        ((cur_px - prev_c) / prev_c * 100.0) if (prev_c and prev_c > 0) else 0.0
    )
    return {
        "isin": isin,
        "name": name,
        "quantity": round(net_size, 8),
        "average_price": round(average_buy_in, 4),
        "current_price": round(cur_px, 4),
        "value": round(pos_value, 2),
        "market_value": round(pos_value, 2),
        "invested": round(pos_invested, 2),
        "profit_loss": round(pnl_val, 2),
        "profit_loss_percent": round(pnl_pct, 2),
        "daily_pnl": round(daily_pnl, 2),
        "daily_pnl_percent": round(daily_pct, 2),
        "instrument_type": str(pos.get("instrumentType") or "").lower(),
        "currency": "EUR",
    }


def parse_ticker_price(payload: dict[str, Any]) -> float | None:
    """Extract best numeric price from a Trade Republic ticker message."""
    price, _ = parse_ticker_quote(payload)
    return price


def parse_ticker_quote(payload: dict[str, Any]) -> tuple[float | None, float | None]:
    """Extract (last_price, prev_close) from a Trade Republic ticker message."""

    def _parse_p(val: Any) -> float | None:
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, dict) and val.get("price") is not None:
            with contextlib.suppress(ValueError, TypeError):
                return float(val["price"])
        return None

    last = (
        _parse_p(payload.get("last"))
        or _parse_p(payload.get("bid"))
        or _parse_p(payload.get("ask"))
        or _parse_p(payload.get("price"))
    )
    prev_close = _parse_p(payload.get("pre")) or _parse_p(payload.get("open"))
    return last, prev_close
