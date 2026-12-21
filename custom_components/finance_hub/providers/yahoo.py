"""Lightweight Yahoo Finance quote & chart resolver for Security Detail views."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import aiohttp

_LOGGER = logging.getLogger(__name__)

_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36"
)

_RANGE_INTERVALS = {
    "1d": ("1d", "15m"),
    "5d": ("5d", "1h"),
    "1mo": ("1mo", "1d"),
    "3mo": ("3mo", "1d"),
    "1y": ("1y", "1wk"),
}


async def async_fetch_yahoo_quote_and_chart(
    session: aiohttp.ClientSession,
    query: str,
    range_str: str = "1mo",
) -> dict[str, Any] | None:
    """Resolve ISIN/ticker via Yahoo Finance search and fetch quote + chart points."""
    q = (query or "").strip()
    if not q:
        return None
    rng, interval = _RANGE_INTERVALS.get(range_str.lower(), ("1mo", "1d"))
    headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}

    symbol = (
        q
        if ("." in q or "-" in q or len(q) <= 6)
        and not (len(q) == 12 and q[:2].isalpha())
        else ""
    )
    if not symbol:
        search_url = f"https://query1.finance.yahoo.com/v1/finance/search?q={quote(q)}&quotesCount=3&newsCount=0"
        try:
            async with session.get(
                search_url, headers=headers, timeout=aiohttp.ClientTimeout(total=8)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    quotes = data.get("quotes") or []
                    if quotes and isinstance(quotes[0], dict):
                        symbol = str(quotes[0].get("symbol") or "").strip()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Yahoo search failed for %s: %s", q, err)

    if not symbol:
        return None

    chart_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}?range={rng}&interval={interval}"
    try:
        async with session.get(
            chart_url, headers=headers, timeout=aiohttp.ClientTimeout(total=8)
        ) as resp:
            if resp.status != 200:
                return None
            payload = await resp.json(content_type=None)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Yahoo chart failed for %s: %s", symbol, err)
        return None

    result_list = (payload.get("chart") or {}).get("result") or []
    if not result_list or not isinstance(result_list[0], dict):
        return None
    res0 = result_list[0]
    meta = res0.get("meta") or {}
    timestamps = res0.get("timestamp") or []
    closes = ((res0.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    points: list[dict[str, Any]] = []
    for ts, cl in zip(timestamps, closes, strict=False):
        if cl is not None:
            points.append({"ts": int(ts), "close": round(float(cl), 4)})

    price = meta.get("regularMarketPrice")
    prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
    change_pct: float | None = None
    if price is not None and prev_close:
        try:
            change_pct = round(
                ((float(price) - float(prev_close)) / float(prev_close)) * 100.0, 2
            )
        except TypeError, ValueError, ZeroDivisionError:
            change_pct = None

    return {
        "symbol": symbol,
        "exchange": meta.get("exchangeName") or meta.get("fullExchangeName") or "",
        "currency": meta.get("currency") or "EUR",
        "price": round(float(price), 4) if price is not None else None,
        "change_pct": change_pct,
        "high_52w": meta.get("fiftyTwoWeekHigh"),
        "low_52w": meta.get("fiftyTwoWeekLow"),
        "chart_points": points,
        "yahoo_url": f"https://finance.yahoo.com/quote/{quote(symbol)}",
    }


async def async_fetch_yahoo_daily_history(
    session: aiohttp.ClientSession,
    query: str,
    range_str: str = "2y",
) -> dict[str, Any] | None:
    """Resolve ISIN/ticker and fetch daily close price history + friendly security name."""
    from datetime import UTC, datetime

    q = (query or "").strip()
    if not q:
        return None
    headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    symbol = (
        q
        if ("." in q or "-" in q or len(q) <= 6)
        and not (len(q) == 12 and q[:2].isalpha())
        else ""
    )
    resolved_name = ""
    if not symbol:
        search_url = f"https://query1.finance.yahoo.com/v1/finance/search?q={quote(q)}&quotesCount=5&newsCount=0"
        try:
            async with session.get(
                search_url, headers=headers, timeout=aiohttp.ClientTimeout(total=8)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    quotes = data.get("quotes") or []
                    # Prefer EUR exchanges (.DE, .F, .AS, .PA, .MI) when available
                    best = None
                    for item in quotes:
                        if not isinstance(item, dict) or not item.get("symbol"):
                            continue
                        sym = str(item["symbol"])
                        if any(
                            sym.endswith(sfx)
                            for sfx in (".DE", ".F", ".AS", ".PA", ".MI")
                        ):
                            best = item
                            break
                        if best is None:
                            best = item
                    if best is not None:
                        symbol = str(best.get("symbol") or "").strip()
                        resolved_name = str(
                            best.get("longname") or best.get("shortname") or ""
                        ).strip()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Yahoo history search failed for %s: %s", q, err)

    if not symbol:
        return None

    chart_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}?range={range_str}&interval=1d"
    try:
        async with session.get(
            chart_url, headers=headers, timeout=aiohttp.ClientTimeout(total=8)
        ) as resp:
            if resp.status != 200:
                return None
            payload = await resp.json(content_type=None)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Yahoo daily history failed for %s: %s", symbol, err)
        return None

    result_list = (payload.get("chart") or {}).get("result") or []
    if not result_list or not isinstance(result_list[0], dict):
        return None
    res0 = result_list[0]
    meta = res0.get("meta") or {}
    timestamps = res0.get("timestamp") or []
    closes = ((res0.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    daily_closes: dict[str, float] = {}
    for ts, cl in zip(timestamps, closes, strict=False):
        if cl is not None and float(cl) > 0:
            ds = datetime.fromtimestamp(int(ts), tz=UTC).strftime("%Y-%m-%d")
            daily_closes[ds] = round(float(cl), 4)
    if not daily_closes:
        return None

    name = str(
        meta.get("longName") or meta.get("shortName") or resolved_name or ""
    ).strip()
    return {
        "symbol": symbol,
        "name": name,
        "currency": str(meta.get("currency") or "EUR").upper(),
        "daily_closes": daily_closes,
    }
