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
        except (TypeError, ValueError, ZeroDivisionError):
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


def _is_valid_isin(value: str) -> bool:
    code = (value or "").strip().upper()
    return len(code) == 12 and code[:2].isalpha() and code[2:].isalnum()


async def async_fetch_justetf_daily_history(
    session: aiohttp.ClientSession,
    isin: str,
    *,
    days: int = 730,
) -> dict[str, Any] | None:
    """Fetch EUR daily close history for an ETF ISIN from JustETF's performance-chart API."""
    from datetime import UTC, datetime, timedelta

    code = (isin or "").strip().upper()
    if not _is_valid_isin(code):
        return None
    date_to = datetime.now(UTC).date()
    date_from = date_to - timedelta(days=max(7, int(days)))
    url = (
        f"https://www.justetf.com/api/etfs/{quote(code)}/performance-chart"
        "?locale=en&currency=EUR&valuesType=MARKET_VALUE&reduceData=false"
        "&includeDividends=true&features=DIVIDENDS"
        f"&dateFrom={date_from.isoformat()}&dateTo={date_to.isoformat()}"
    )
    headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    try:
        async with session.get(
            url, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            if resp.status != 200:
                return None
            payload = await resp.json(content_type=None)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("JustETF daily history failed for %s: %s", code, err)
        return None

    if not isinstance(payload, dict):
        return None
    series = payload.get("series") or []
    daily_closes: dict[str, float] = {}
    for item in series:
        if not isinstance(item, dict):
            continue
        ds = str(item.get("date") or "")[:10]
        raw_val = item.get("value")
        val_obj = raw_val.get("raw") if isinstance(raw_val, dict) else raw_val
        if len(ds) != 10 or val_obj is None:
            continue
        try:
            price = float(val_obj)
        except (TypeError, ValueError):
            continue
        if price > 0:
            daily_closes[ds] = round(price, 4)
    if len(daily_closes) < 2:
        return None
    return {
        "symbol": code,
        "name": "",
        "currency": "EUR",
        "source": "justetf",
        "daily_closes": daily_closes,
    }


DEFAULT_MARKET_OVERVIEW_SYMBOLS: tuple[str, ...] = (
    "^GDAXI",
    "^GSPC",
    "^IXIC",
    "IWDA.AS",
    "GC=F",
    "BTC-USD",
    "EURUSD=X",
)


async def async_search_yahoo_tickers(
    session: aiohttp.ClientSession,
    query: str,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Search Yahoo Finance for tickers by symbol, WKN, ISIN, or company name."""
    q = (query or "").strip()
    if not q:
        return []
    safe_limit = max(1, min(int(limit), 25))
    headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    url = (
        f"https://query1.finance.yahoo.com/v1/finance/search"
        f"?q={quote(q)}&quotesCount={safe_limit}&newsCount=0"
    )
    try:
        async with session.get(
            url, headers=headers, timeout=aiohttp.ClientTimeout(total=8)
        ) as resp:
            if resp.status != 200:
                return []
            payload = await resp.json(content_type=None)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Yahoo ticker search failed for %s: %s", q, err)
        return []
    quotes = payload.get("quotes") or []
    return [
        {
            "symbol": str(item.get("symbol") or ""),
            "name": str(item.get("longname") or item.get("shortname") or ""),
            "exchange": str(item.get("exchDisp") or item.get("exchange") or ""),
            "quote_type": str(item.get("quoteType") or ""),
            "currency": str(item.get("currency") or ""),
        }
        for item in quotes
        if isinstance(item, dict) and item.get("symbol")
    ][:safe_limit]


async def async_fetch_yahoo_historical(
    session: aiohttp.ClientSession,
    symbol: str,
    *,
    period: str = "1mo",
    interval: str = "1d",
) -> dict[str, Any] | None:
    """Fetch OHLCV historical chart data from Yahoo Finance."""
    from datetime import UTC, datetime

    sym = (symbol or "").strip()
    if not sym:
        return None
    headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}"
        f"?range={quote(period)}&interval={quote(interval)}"
    )
    try:
        async with session.get(
            url, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            if resp.status != 200:
                return None
            payload = await resp.json(content_type=None)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Yahoo historical failed for %s: %s", sym, err)
        return None
    results = (payload.get("chart") or {}).get("result") or []
    if not results or not isinstance(results[0], dict):
        return None
    res0 = results[0]
    meta = res0.get("meta") or {}
    timestamps = res0.get("timestamp") or []
    q0 = ((res0.get("indicators") or {}).get("quote") or [{}])[0]
    opens = q0.get("open") or []
    highs = q0.get("high") or []
    lows = q0.get("low") or []
    closes = q0.get("close") or []
    volumes = q0.get("volume") or []
    bars: list[dict[str, Any]] = []
    for idx, ts in enumerate(timestamps):
        cl = closes[idx] if idx < len(closes) else None
        if cl is None:
            continue
        bars.append(
            {
                "date": datetime.fromtimestamp(int(ts), tz=UTC).isoformat().replace("+00:00", "Z"),
                "open": round(float(opens[idx]), 4) if idx < len(opens) and opens[idx] is not None else None,
                "high": round(float(highs[idx]), 4) if idx < len(highs) and highs[idx] is not None else None,
                "low": round(float(lows[idx]), 4) if idx < len(lows) and lows[idx] is not None else None,
                "close": round(float(cl), 4),
                "volume": int(volumes[idx]) if idx < len(volumes) and volumes[idx] is not None else None,
            }
        )
    return {
        "symbol": str(meta.get("symbol") or sym),
        "currency": str(meta.get("currency") or "EUR"),
        "exchange": str(meta.get("exchangeName") or ""),
        "period": period,
        "interval": interval,
        "bars": bars,
    }


async def async_fetch_yahoo_market_overview(
    session: aiohttp.ClientSession,
    symbols: list[str] | tuple[str, ...] | None = None,
) -> dict[str, dict[str, Any]]:
    """Fetch quote snapshots concurrently for indices, ETFs, FX, commodities, and crypto."""
    import asyncio

    targets = [str(s).strip() for s in (symbols or DEFAULT_MARKET_OVERVIEW_SYMBOLS) if str(s).strip()]
    sem = asyncio.Semaphore(4)

    async def _one(sym: str) -> tuple[str, dict[str, Any] | None]:
        async with sem:
            data = await async_fetch_yahoo_quote_and_chart(session, sym, range_str="5d")
            if data is not None:
                data.pop("chart_points", None)
            return sym, data

    pairs = await asyncio.gather(*(_one(s) for s in targets))
    return {sym: val for sym, val in pairs if val is not None}
