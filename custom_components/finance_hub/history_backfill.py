"""Retroactive snapshot & monthly cashflow backfill (Finanzfluss 42m opt-in + MoneyManager + tx)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .analytics import is_internal_transfer
from .const import DOMAIN
from .providers import CONNECTION_TYPE_FINANZFLUSS, CONNECTION_TYPE_MONEYMANAGER

_LOGGER = logging.getLogger(__name__)

_MONTH_ABBR = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "mär": 3,
    "apr": 4,
    "may": 5,
    "mai": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "okt": 10,
    "nov": 11,
    "dec": 12,
    "dez": 12,
}


def _parse_mm_month(raw: str) -> str | None:
    parts = str(raw or "").strip().split()
    if len(parts) == 2 and parts[1].isdigit():
        m = _MONTH_ABBR.get(parts[0].lower()[:3])
        if m:
            return f"{parts[1]}-{m:02d}-01"
    return None


def _iter_provider_data(hass: HomeAssistant, conn_type: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    domain_data = hass.data.get(DOMAIN, {})
    for eid, coord in domain_data.items():
        if (
            str(eid).startswith("_")
            or getattr(coord, "connection_type", None) != conn_type
        ):
            continue
        cdata = getattr(coord, "data", None)
        if isinstance(cdata, dict):
            out.append(cdata)
    return out


def _can_backfill_slot(snaps: dict[str, dict[str, Any]], ds: str) -> bool:
    """Return True if a snapshot date is missing, zero/empty, or previously backfilled."""
    if ds not in snaps:
        return True
    cur = snaps[ds]
    if float(cur.get("net_worth") or 0.0) <= 0.0:
        return True
    return bool(cur.get("backfilled") or cur.get("incomplete"))


def _has_healthy_depot_history(snaps: dict[str, dict[str, Any]]) -> bool:
    """Return True if stored snapshots already contain a healthy (>1000 EUR) depot value."""
    return any(float(v.get("total_depot") or 0.0) > 1000.0 for v in snaps.values())


def _is_flat_depot_series(depot_vals: list[tuple[str, float]]) -> bool:
    if len(depot_vals) < 3:
        return False
    first = depot_vals[0][1]
    return first > 0 and all(abs(v - first) < 0.05 for _, v in depot_vals)


async def async_build_yahoo_portfolio_history(
    hass: HomeAssistant,
    positions: list[dict[str, Any]],
    *,
    fx_rates: dict[str, float] | None = None,
    range_str: str = "2y",
    refresh_stale: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Build daily reconstructed portfolio value & TWROR curve using cached Yahoo daily closes."""
    import asyncio
    from datetime import UTC, datetime, timedelta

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
                # Cache negative result briefly (2h TTL) so non-listed assets aren't hammered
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

    # Collect all trading dates across resolved positions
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
    # Build continuous daily series forward-filling weekends/holidays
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


def backfill_historical_snapshots(
    hass: HomeAssistant,
    history_store: Any,
    *,
    all_txs: list[dict[str, Any]],
    own_ibans: set[str],
    own_names: set[str],
    portfolio: dict[str, Any],
    ff_backfill_enabled: bool = False,
    yahoo_depot_by_date: dict[str, float] | None = None,
) -> None:
    """Backfill missing or zero past snapshots from MoneyManager, transactions, Yahoo, and Finanzfluss."""
    snaps: dict[str, dict[str, Any]] = history_store.data.setdefault("snapshots", {})
    cur_cash = float(portfolio.get("total_cash") or 0.0)
    cur_depot = float(portfolio.get("total_depot") or 0.0)
    base_nw = float(portfolio.get("total_net_worth") or (cur_cash + cur_depot))

    # Boot-race guard: never let a 0-depot partial boot overwrite healthy history
    if cur_depot <= 0.0 and _has_healthy_depot_history(snaps):
        return

    yahoo_dates = sorted((yahoo_depot_by_date or {}).keys())

    def _depot_for_date(ds: str) -> float:
        if yahoo_depot_by_date and ds in yahoo_depot_by_date:
            return round(float(yahoo_depot_by_date[ds]), 2)
        if yahoo_dates:
            # Find nearest prior Yahoo trading day (forward fill across weekends/holidays)
            prev = None
            for yd in yahoo_dates:
                if yd <= ds:
                    prev = yd
                else:
                    break
            if prev is not None and yahoo_depot_by_date:
                return round(float(yahoo_depot_by_date[prev]), 2)
        return round(cur_depot, 2)

    # 1. MoneyManager assetChartData (cached, non-destructive)
    for mm_raw in _iter_provider_data(hass, CONNECTION_TYPE_MONEYMANAGER):
        mm_inner = (
            mm_raw.get("data") if isinstance(mm_raw.get("data"), dict) else mm_raw
        )
        chart = (mm_inner.get("asset_chart_data") or {}).get("assetChartData") or []
        for pt in chart:
            if not isinstance(pt, dict):
                continue
            dt = _parse_mm_month(str(pt.get("month") or ""))
            val = float(pt.get("assetMoney") or 0.0)
            if dt and val > 0 and _can_backfill_slot(snaps, dt):
                snaps[dt] = {
                    "date": dt,
                    "net_worth": round(val, 2),
                    "total_cash": round(val, 2),
                    "total_depot": 0.0,
                    "etfs_total": 0.0,
                    "stocks_total": 0.0,
                    "crypto_total": 0.0,
                    "backfilled": True,
                }

    # 2. Finanzfluss explicit wealth history points (if available)
    for ff_data in _iter_provider_data(hass, CONNECTION_TYPE_FINANZFLUSS):
        for pt in ff_data.get("history_points") or []:
            dt = str(pt.get("date") or "")[:10]
            nw = float(pt.get("net_worth") or 0.0)
            if len(dt) == 10 and nw > 0 and _can_backfill_slot(snaps, dt):
                dep_val = (
                    _depot_for_date(dt)
                    if yahoo_depot_by_date
                    else round(max(0.0, nw - cur_cash), 2)
                )
                snaps[dt] = {
                    "date": dt,
                    "net_worth": round(nw, 2),
                    "total_cash": round(cur_cash, 2),
                    "total_depot": dep_val,
                    "etfs_total": float(portfolio.get("etfs_total") or 0.0),
                    "stocks_total": float(portfolio.get("stocks_total") or 0.0),
                    "crypto_total": float(portfolio.get("crypto_total") or 0.0),
                    "backfilled": True,
                }

    # 3. Daily backwards reconstruction from stored transactions (using Yahoo depot history when available)
    if all_txs and base_nw > 0:
        daily_flow: dict[str, float] = {}
        earliest: str | None = None
        for tx in all_txs:
            dt = str(tx.get("date") or "")[:10]
            if len(dt) != 10:
                continue
            if earliest is None or dt < earliest:
                earliest = dt
            if not is_internal_transfer(tx, own_ibans, own_names):
                daily_flow[dt] = daily_flow.get(dt, 0.0) + float(
                    tx.get("amount") or 0.0
                )
        if earliest:
            today_dt = datetime.now(UTC).date()
            try:
                start_dt = max(
                    datetime.fromisoformat(earliest).date(),
                    today_dt - timedelta(days=730),
                )
                run_cash = cur_cash
                cur_dt = today_dt
                while cur_dt >= start_dt:
                    ds = cur_dt.isoformat()
                    if _can_backfill_slot(snaps, ds):
                        dep_val = _depot_for_date(ds)
                        snaps[ds] = {
                            "date": ds,
                            "net_worth": round(max(0.0, run_cash + dep_val), 2),
                            "total_cash": round(max(0.0, run_cash), 2),
                            "total_depot": dep_val,
                            "etfs_total": float(portfolio.get("etfs_total") or 0.0),
                            "stocks_total": float(portfolio.get("stocks_total") or 0.0),
                            "crypto_total": float(portfolio.get("crypto_total") or 0.0),
                            "backfilled": True,
                        }
                    run_cash -= daily_flow.get(ds, 0.0)
                    cur_dt -= timedelta(days=1)
            except ValueError as err:
                _LOGGER.debug(
                    "Invalid earliest transaction date %r during backfill: %s",
                    earliest,
                    err,
                )

    # 4. 42-month Finanzfluss cashflow_periods snapshot backfill with daily interpolation
    if not ff_backfill_enabled or base_nw <= 0:
        return
    now = datetime.now(UTC)
    has_zero_gaps = any(float(v.get("net_worth") or 0.0) <= 0.0 for v in snaps.values())
    last_raw = history_store.data.get("ff_backfill_last_run")
    if isinstance(last_raw, str) and not has_zero_gaps:
        try:
            if now - datetime.fromisoformat(last_raw) < timedelta(hours=24):
                return
        except ValueError as err:
            _LOGGER.debug(
                "Invalid ff_backfill_last_run timestamp %r: %s", last_raw, err
            )

    periods: list[dict[str, Any]] = []
    for ff_data in _iter_provider_data(hass, CONNECTION_TYPE_FINANZFLUSS):
        periods.extend(ff_data.get("cashflow_periods") or [])
    if not periods:
        return

    run_nw = base_nw
    anchors: list[tuple[str, float]] = []
    for p in sorted(periods, key=lambda x: str(x.get("month") or ""), reverse=True):
        ym = str(p.get("month") or "")
        if len(ym) != 7:
            continue
        ds = f"{ym}-01"
        anchors.append((ds, round(max(0.0, run_nw), 2)))
        net_delta = float(p.get("income") or 0.0) - float(p.get("expenses") or 0.0)
        run_nw -= net_delta

    anchors.sort(key=lambda item: item[0])
    for idx, (ds, nw_val) in enumerate(anchors):
        if _can_backfill_slot(snaps, ds):
            snaps[ds] = {
                "date": ds,
                "net_worth": nw_val,
                "total_cash": round(min(cur_cash, nw_val), 2),
                "total_depot": round(max(0.0, nw_val - cur_cash), 2),
                "etfs_total": float(portfolio.get("etfs_total") or 0.0),
                "stocks_total": float(portfolio.get("stocks_total") or 0.0),
                "crypto_total": float(portfolio.get("crypto_total") or 0.0),
                "backfilled": True,
            }
        # Interpolate daily points between consecutive monthly anchors for smooth 1Y/MAX charts
        if idx + 1 < len(anchors):
            next_ds, next_nw = anchors[idx + 1]
            try:
                d0 = datetime.fromisoformat(ds).date()
                d1 = datetime.fromisoformat(next_ds).date()
                span = (d1 - d0).days
                if 1 < span <= 35:
                    for offset in range(1, span):
                        cur_ds = (d0 + timedelta(days=offset)).isoformat()
                        if _can_backfill_slot(snaps, cur_ds):
                            interp_nw = round(
                                nw_val + (next_nw - nw_val) * (offset / span), 2
                            )
                            snaps[cur_ds] = {
                                "date": cur_ds,
                                "net_worth": interp_nw,
                                "total_cash": round(min(cur_cash, interp_nw), 2),
                                "total_depot": round(max(0.0, interp_nw - cur_cash), 2),
                                "etfs_total": float(portfolio.get("etfs_total") or 0.0),
                                "stocks_total": float(
                                    portfolio.get("stocks_total") or 0.0
                                ),
                                "crypto_total": float(
                                    portfolio.get("crypto_total") or 0.0
                                ),
                                "backfilled": True,
                            }
            except ValueError as err:
                _LOGGER.debug(
                    "Skipping invalid anchor date pair (%r, %r): %s", ds, next_ds, err
                )
    history_store.data["ff_backfill_last_run"] = now.isoformat()


def merge_backfill_monthly_series(
    analytics: dict[str, Any],
    hass: HomeAssistant,
    *,
    ff_backfill_enabled: bool = False,
) -> None:
    """Merge MoneyManager & optional Finanzfluss monthly summaries without duplicating existing months."""
    existing: dict[str, dict[str, Any]] = {
        str(m["month"]): dict(m)
        for m in (analytics.get("monthly_series") or [])
        if isinstance(m, dict) and m.get("month")
    }

    # MoneyManager yearly monthly_breakdown (only for months without bank transactions)
    for mm_raw in _iter_provider_data(hass, CONNECTION_TYPE_MONEYMANAGER):
        mm_inner = (
            mm_raw.get("data") if isinstance(mm_raw.get("data"), dict) else mm_raw
        )
        for key in ("summary_current_year", "summary_prev_year"):
            mb = (mm_inner.get(key) or {}).get("monthly_breakdown") or {}
            if not isinstance(mb, dict):
                continue
            for ym, vals in mb.items():
                if not isinstance(vals, dict) or len(str(ym)) != 7 or ym in existing:
                    continue
                existing[ym] = {
                    "month": ym,
                    "income": round(float(vals.get("income") or 0.0), 2),
                    "expenses": round(
                        abs(float(vals.get("expenses") or vals.get("outcome") or 0.0)),
                        2,
                    ),
                }

    # Optional 42-month Finanzfluss cashflow_periods (only for missing months)
    if ff_backfill_enabled:
        for ff_data in _iter_provider_data(hass, CONNECTION_TYPE_FINANZFLUSS):
            for p in ff_data.get("cashflow_periods") or []:
                ym = str(p.get("month") or "")
                if len(ym) == 7 and ym not in existing:
                    existing[ym] = {
                        "month": ym,
                        "income": round(float(p.get("income") or 0.0), 2),
                        "expenses": round(abs(float(p.get("expenses") or 0.0)), 2),
                    }

    analytics["monthly_series"] = [existing[k] for k in sorted(existing.keys())]
