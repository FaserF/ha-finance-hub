"""Yahoo Finance / JustETF daily close portfolio history reconstruction."""

from __future__ import annotations

import asyncio
import html
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN

_CRYPTO_ISIN_TO_YAHOO: dict[str, str] = {
    "XF000BTC0017": "BTC-EUR",
    "XF000ETH0011": "ETH-EUR",
    "XF000SOL0019": "SOL-EUR",
    "XF000XRP0018": "XRP-EUR",
    "XF000ADA0015": "ADA-EUR",
    "XF000LTC0014": "LTC-EUR",
}

_CRYPTO_NAME_TO_YAHOO: dict[str, str] = {
    "bitcoin": "BTC-EUR",
    "ethereum": "ETH-EUR",
    "solana": "SOL-EUR",
    "ripple": "XRP-EUR",
    "xrp": "XRP-EUR",
    "cardano": "ADA-EUR",
    "litecoin": "LTC-EUR",
}

_T212_SUFFIX_TO_YAHOO: tuple[tuple[str, str], ...] = (
    ("_US_EQ", ""),
    ("_DE_EQ", ".DE"),
    ("_NL_EQ", ".AS"),
    ("_FR_EQ", ".PA"),
    ("_ES_EQ", ".MC"),
    ("_IT_EQ", ".MI"),
    ("_CH_EQ", ".SW"),
    ("_UK_EQ", ".L"),
    ("_CA_EQ", ".TO"),
)


def resolve_yahoo_query(pos: dict[str, Any]) -> str:
    """Map crypto ISINs, names, and Trading 212 ticker slugs to Yahoo Finance symbols."""
    isin = str(pos.get("isin") or "").strip().upper()
    if isin in _CRYPTO_ISIN_TO_YAHOO:
        return _CRYPTO_ISIN_TO_YAHOO[isin]
    ticker = str(pos.get("ticker") or pos.get("symbol") or "").strip().upper()
    name_low = str(pos.get("name") or "").strip().lower()
    if str(pos.get("asset_class") or "").lower() == "crypto" or isin.startswith("XF"):
        for kw, sym in _CRYPTO_NAME_TO_YAHOO.items():
            if kw in name_low or ticker == kw.upper():
                return sym
    for suffix, y_suffix in _T212_SUFFIX_TO_YAHOO:
        if ticker.endswith(suffix):
            base = ticker[: -len(suffix)].replace("_", "-")
            return f"{base}{y_suffix}"
    if name_low in _CRYPTO_NAME_TO_YAHOO:
        return _CRYPTO_NAME_TO_YAHOO[name_low]
    return str(
        pos.get("isin") or pos.get("ticker") or pos.get("name") or ""
    ).strip()


def _pos_key(pos: dict[str, Any]) -> str:
    return (
        str(pos.get("isin") or pos.get("ticker") or pos.get("id") or "")
        .strip()
        .upper()
    )


def _fx_divisor(curr: str, rates: dict[str, float]) -> float:
    code = curr.upper()
    if code == "GBX":
        return (rates.get("GBP", 0.85) or 0.85) * 100.0
    return rates.get(code, 1.0) or 1.0


def build_yahoo_by_date(
    yahoo_history: list[dict[str, Any]],
) -> dict[str, dict[str, float]]:
    """Index reconstructed Yahoo history by ISO date with depot and per-class totals."""
    out: dict[str, dict[str, float]] = {}
    for pt in yahoo_history:
        ds = str(pt.get("date") or "")[:10]
        tot = float(pt.get("total_depot") or 0.0)
        if not ds or tot <= 0:
            continue
        entry: dict[str, float] = {"total_depot": round(tot, 2)}
        for fld in (
            "etfs_total",
            "stocks_total",
            "crypto_total",
            "etc_total",
            "other_total",
        ):
            if pt.get(fld) is not None:
                entry[fld] = round(float(pt[fld]), 2)
        out[ds] = entry
    return out


def _apply_daily_pnl_and_price_from_cache(
    positions: list[dict[str, Any]],
    cache: dict[str, dict[str, Any]],
    rates: dict[str, float],
) -> None:
    """Populate daily_pnl / daily_pnl_percent (and missing crypto qty/price) from cached closes."""
    for pos in positions:
        key = _pos_key(pos)
        cached_data = (cache.get(key) or {}).get("data") if key in cache else None
        if not isinstance(cached_data, dict):
            continue
        raw_closes = cached_data.get("daily_closes") or {}
        closes = {
            str(d): float(c)
            for d, c in raw_closes.items()
            if c is not None and float(c) > 0
        }
        if not closes:
            continue
        sorted_ds = sorted(closes.keys())
        curr = str(cached_data.get("currency") or "EUR").upper()
        fx = _fx_divisor(curr, rates)
        latest_close_eur = closes[sorted_ds[-1]] / fx
        mv = float(pos.get("market_value") or pos.get("value") or 0.0)

        # Backfill missing quantity/current_price (e.g. Trade Republic legacy crypto cache)
        qty = float(pos.get("quantity") or 0.0)
        cur_px = float(pos.get("current_price") or 0.0)
        if cur_px <= 0 and latest_close_eur > 0:
            pos["current_price"] = round(latest_close_eur, 4)
            cur_px = latest_close_eur
        if qty <= 0 and mv > 0 and latest_close_eur > 0:
            pos["quantity"] = round(mv / latest_close_eur, 8)

        # Compute daily PnL from the last two distinct trading-day closes (skip weekend/holiday flat carry-forwards)
        if (
            len(sorted_ds) >= 2
            and mv > 0
            and abs(float(pos.get("daily_pnl") or 0.0)) < 1e-9
            and abs(float(pos.get("daily_pnl_percent") or 0.0)) < 1e-9
        ):
            last_c = closes[sorted_ds[-1]]
            prev_c = closes[sorted_ds[-2]]
            if abs(prev_c - last_c) <= 1e-9:
                for ds_cand in reversed(sorted_ds[-7:-1]):
                    cand = closes[ds_cand]
                    if abs(cand - last_c) > 1e-9:
                        prev_c = cand
                        break
            if prev_c > 0:
                pct = ((last_c - prev_c) / prev_c) * 100.0
                prev_mv = mv * (prev_c / last_c)
                pos["daily_pnl_percent"] = round(pct, 2)
                pos["daily_pnl"] = round(mv - prev_mv, 2)


async def async_build_yahoo_portfolio_history(
    hass: HomeAssistant,
    positions: list[dict[str, Any]],
    *,
    fx_rates: dict[str, float] | None = None,
    range_str: str = "2y",
    refresh_stale: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Build daily reconstructed portfolio value, class totals & TWROR curve using cached closes."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from .mariadb_kv import HubStore
    from .providers.yahoo import (
        _is_valid_isin,
        async_fetch_justetf_daily_history,
        async_fetch_yahoo_daily_history,
    )

    active_pos = [
        p
        for p in positions
        if float(p.get("market_value") or p.get("value") or 0.0) > 0
    ]
    if not active_pos:
        return [], {}

    store = HubStore(hass, 1, f"{DOMAIN}.yahoo_history_cache")
    raw_cache = await store.async_load()
    cache: dict[str, dict[str, Any]] = raw_cache if isinstance(raw_cache, dict) else {}
    now = datetime.now(UTC)
    ttl = timedelta(hours=24)
    rates = {
        "EUR": 1.0,
        "USD": float((fx_rates or {}).get("USD") or 1.08),
        "CHF": float((fx_rates or {}).get("CHF") or 0.94),
        "GBP": float((fx_rates or {}).get("GBP") or 0.85),
    }

    enriched_names: dict[str, str] = {}
    dirty = False

    stale_keys: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    for pos in active_pos:
        key = _pos_key(pos)
        if not key or key in seen_keys:
            continue
        seen_keys.add(key)
        entry = cache.get(key)
        query = resolve_yahoo_query(pos)
        is_fresh = False
        if isinstance(entry, dict) and entry.get("updated_at"):
            if entry.get("data") is None and (
                not entry.get("tried_justetf") or query.upper() != key
            ):
                is_fresh = False
            else:
                try:
                    ts = datetime.fromisoformat(str(entry["updated_at"]))
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=UTC)
                    is_fresh = (now - ts) < ttl
                except ValueError:
                    is_fresh = False
        if not is_fresh and refresh_stale and query:
            stale_keys.append((key, query))

    if stale_keys:
        session = async_get_clientsession(hass)
        sem = asyncio.Semaphore(4)

        async def _fetch_one(k: str, q: str) -> None:
            nonlocal dirty
            isin_candidate = (
                k
                if _is_valid_isin(k) and not k.startswith("XF")
                else (q if _is_valid_isin(q) and not q.startswith("XF") else "")
            )
            res: dict[str, Any] | None = None
            async with sem:
                if isin_candidate:
                    res = await async_fetch_justetf_daily_history(
                        session, isin_candidate
                    )
                if not (res and res.get("daily_closes")):
                    res = await async_fetch_yahoo_daily_history(
                        session, q, range_str=range_str
                    )
            if res and res.get("daily_closes"):
                cache[k] = {
                    "updated_at": now.isoformat(),
                    "tried_justetf": True,
                    "data": res,
                }
                dirty = True
            else:
                cache[k] = {
                    "updated_at": (now - timedelta(hours=22)).isoformat(),
                    "tried_justetf": True,
                    "data": None,
                }
                dirty = True

        await asyncio.gather(
            *(_fetch_one(k, q) for k, q in stale_keys[:40]),
            return_exceptions=True,
        )
        if dirty:
            await store.async_save(cache)

    _apply_daily_pnl_and_price_from_cache(active_pos, cache, rates)

    all_dates_set: set[str] = set()
    pos_series: list[tuple[float, str, dict[str, float] | None]] = []
    for pos in active_pos:
        mv = float(pos.get("market_value") or pos.get("value") or 0.0)
        cls = str(pos.get("asset_class") or "stock").lower()
        key = _pos_key(pos)
        cached_data = (cache.get(key) or {}).get("data") if key in cache else None
        if isinstance(cached_data, dict) and cached_data.get("daily_closes"):
            closes: dict[str, float] = {
                str(d): float(c)
                for d, c in cached_data["daily_closes"].items()
                if float(c or 0.0) > 0
            }
            if closes:
                curr = str(cached_data.get("currency") or "EUR").upper()
                fx = _fx_divisor(curr, rates)
                latest_dt = max(closes.keys())
                latest_close_eur = closes[latest_dt] / fx
                scale = (mv / latest_close_eur) if latest_close_eur > 0 else 0.0
                scaled = {d: (c / fx) * scale for d, c in closes.items()}
                all_dates_set.update(scaled.keys())
                pos_series.append((mv, cls, scaled))
                nm = html.unescape(str(cached_data.get("name") or "")).strip()
                if nm and key:
                    enriched_names[key] = nm
                continue
        pos_series.append((mv, cls, None))

    if not all_dates_set:
        return [], enriched_names

    sorted_dates = sorted(all_dates_set)
    last_val: list[float] = [
        mv if series is None else series[min(series.keys())]
        for mv, _, series in pos_series
    ]
    raw_totals: list[tuple[str, float, dict[str, float]]] = []
    for ds in sorted_dates:
        tot = 0.0
        by_cls = {
            "etf": 0.0,
            "stock": 0.0,
            "crypto": 0.0,
            "etc": 0.0,
            "other": 0.0,
        }
        for idx, (mv, cls, series) in enumerate(pos_series):
            if series is None:
                val = mv
            else:
                if ds in series:
                    last_val[idx] = series[ds]
                val = last_val[idx]
            tot += val
            bucket = cls if cls in by_cls else "other"
            by_cls[bucket] += val
        if tot > 0:
            raw_totals.append((ds, round(tot, 2), by_cls))

    if len(raw_totals) < 2:
        return [], enriched_names

    base_val = raw_totals[0][1]
    history_out = [
        {
            "date": ds,
            "total_depot": val,
            "etfs_total": round(by_cls["etf"], 2),
            "stocks_total": round(by_cls["stock"], 2),
            "crypto_total": round(by_cls["crypto"], 2),
            "etc_total": round(by_cls["etc"], 2),
            "other_total": round(by_cls["other"], 2),
            "twror_pct": round(((val - base_val) / base_val) * 100.0, 2)
            if base_val > 0
            else 0.0,
            "source": "market_reconstructed",
        }
        for ds, val, by_cls in raw_totals
    ]
    return history_out, enriched_names
