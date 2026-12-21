"""Yahoo Finance / JustETF daily close portfolio history reconstruction."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN


async def async_build_yahoo_portfolio_history(
    hass: HomeAssistant,
    positions: list[dict[str, Any]],
    *,
    fx_rates: dict[str, float] | None = None,
    range_str: str = "2y",
    refresh_stale: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Build daily reconstructed portfolio value & TWROR curve using cached Yahoo daily closes."""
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

    def _pos_key(pos: dict[str, Any]) -> str:
        return (
            str(pos.get("isin") or pos.get("ticker") or pos.get("id") or "")
            .strip()
            .upper()
        )

    stale_keys: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    for pos in active_pos:
        key = _pos_key(pos)
        if not key or key in seen_keys:
            continue
        seen_keys.add(key)
        entry = cache.get(key)
        is_fresh = False
        if isinstance(entry, dict) and entry.get("updated_at"):
            if entry.get("data") is None and not entry.get("tried_justetf"):
                is_fresh = False
            else:
                try:
                    ts = datetime.fromisoformat(str(entry["updated_at"]))
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=UTC)
                    is_fresh = (now - ts) < ttl
                except ValueError:
                    is_fresh = False
        if not is_fresh and refresh_stale:
            query = str(
                pos.get("isin") or pos.get("ticker") or pos.get("name") or ""
            ).strip()
            if query:
                stale_keys.append((key, query))

    if stale_keys:
        session = async_get_clientsession(hass)
        sem = asyncio.Semaphore(4)

        async def _fetch_one(k: str, q: str) -> None:
            nonlocal dirty
            isin_candidate = (
                k if _is_valid_isin(k) else (q if _is_valid_isin(q) else "")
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

    all_dates_set: set[str] = set()
    pos_series: list[tuple[float, dict[str, float] | None]] = []
    for pos in active_pos:
        mv = float(pos.get("market_value") or pos.get("value") or 0.0)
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
                fx = rates.get(curr, 1.0) or 1.0
                latest_dt = max(closes.keys())
                latest_close_eur = closes[latest_dt] / fx
                scale = (mv / latest_close_eur) if latest_close_eur > 0 else 0.0
                scaled = {d: (c / fx) * scale for d, c in closes.items()}
                all_dates_set.update(scaled.keys())
                pos_series.append((mv, scaled))
                nm = str(cached_data.get("name") or "").strip()
                if nm and key:
                    enriched_names[key] = nm
                continue
        pos_series.append((mv, None))

    if not all_dates_set:
        return [], enriched_names

    sorted_dates = sorted(all_dates_set)
    last_val: list[float] = [
        mv if series is None else series[min(series.keys())]
        for mv, series in pos_series
    ]
    raw_totals: list[tuple[str, float]] = []
    for ds in sorted_dates:
        tot = 0.0
        for idx, (mv, series) in enumerate(pos_series):
            if series is None:
                tot += mv
            else:
                if ds in series:
                    last_val[idx] = series[ds]
                tot += last_val[idx]
        if tot > 0:
            raw_totals.append((ds, round(tot, 2)))

    if len(raw_totals) < 2:
        return [], enriched_names

    base_val = raw_totals[0][1]
    history_out = [
        {
            "date": ds,
            "total_depot": val,
            "twror_pct": round(((val - base_val) / base_val) * 100.0, 2)
            if base_val > 0
            else 0.0,
            "source": "market_reconstructed",
        }
        for ds, val in raw_totals
    ]
    return history_out, enriched_names
