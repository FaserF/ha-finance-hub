"""Retroactive snapshot & monthly cashflow backfill (Finanzfluss 42m opt-in + MoneyManager + tx)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .analytics import is_internal_transfer
from .const import DOMAIN
from .history_yahoo import async_build_yahoo_portfolio_history
from .providers import CONNECTION_TYPE_FINANZFLUSS, CONNECTION_TYPE_MONEYMANAGER

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "_MONTH_ABBR",
    "_can_backfill_slot",
    "_has_healthy_depot_history",
    "_is_flat_depot_series",
    "_iter_provider_data",
    "_parse_mm_month",
    "async_build_yahoo_portfolio_history",
    "backfill_historical_snapshots",
    "merge_backfill_monthly_series",
]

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
    yahoo_by_date: dict[str, dict[str, float]] | None = None,
    skip_today: bool = False,
) -> None:
    """Backfill missing or zero past snapshots from MoneyManager, transactions, Yahoo, and Finanzfluss."""
    snaps: dict[str, dict[str, Any]] = history_store.data.setdefault("snapshots", {})
    cur_cash = float(portfolio.get("total_cash") or 0.0)
    cur_depot = float(portfolio.get("total_depot") or 0.0)
    base_nw = float(portfolio.get("total_net_worth") or (cur_cash + cur_depot))

    # Boot-race guard: never let a 0-depot partial boot overwrite healthy history
    if cur_depot <= 0.0 and _has_healthy_depot_history(snaps):
        return

    yahoo_rich_dates = sorted((yahoo_by_date or {}).keys())
    yahoo_dates = yahoo_rich_dates or sorted((yahoo_depot_by_date or {}).keys())

    def _classes_for_date(ds: str) -> dict[str, float | None]:
        if yahoo_by_date:
            row = yahoo_by_date.get(ds)
            if row is None and yahoo_rich_dates:
                prev = None
                for yd in yahoo_rich_dates:
                    if yd <= ds:
                        prev = yd
                    else:
                        break
                row = yahoo_by_date.get(prev) if prev is not None else None
            if isinstance(row, dict):
                return {
                    "etfs_total": round(float(row["etfs_total"]), 2)
                    if row.get("etfs_total") is not None
                    else None,
                    "stocks_total": round(float(row["stocks_total"]), 2)
                    if row.get("stocks_total") is not None
                    else None,
                    "crypto_total": round(float(row["crypto_total"]), 2)
                    if row.get("crypto_total") is not None
                    else None,
                    "etc_total": round(float(row["etc_total"]), 2)
                    if row.get("etc_total") is not None
                    else None,
                }
        return {
            "etfs_total": None,
            "stocks_total": None,
            "crypto_total": None,
            "etc_total": None,
        }

    def _depot_for_date(ds: str) -> float:
        if yahoo_by_date and ds in yahoo_by_date:
            return round(float(yahoo_by_date[ds]["total_depot"]), 2)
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
            if prev is not None:
                if yahoo_by_date and prev in yahoo_by_date:
                    return round(float(yahoo_by_date[prev]["total_depot"]), 2)
                if yahoo_depot_by_date and prev in yahoo_depot_by_date:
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
                    "etfs_total": None,
                    "stocks_total": None,
                    "crypto_total": None,
                    "etc_total": None,
                    "source": "moneymanager_backfill",
                    "backfilled": True,
                }

    # 2. Finanzfluss explicit wealth history points (if available)
    for ff_data in _iter_provider_data(hass, CONNECTION_TYPE_FINANZFLUSS):
        for pt in ff_data.get("history_points") or []:
            dt = str(pt.get("date") or "")[:10]
            nw = float(pt.get("net_worth") or 0.0)
            if len(dt) == 10 and nw > 0 and _can_backfill_slot(snaps, dt):
                has_y = bool(yahoo_by_date or yahoo_depot_by_date)
                dep_val = (
                    _depot_for_date(dt) if has_y else round(max(0.0, nw - cur_cash), 2)
                )
                snaps[dt] = {
                    "date": dt,
                    "net_worth": round(nw, 2),
                    "total_cash": round(cur_cash, 2),
                    "total_depot": dep_val,
                    **_classes_for_date(dt),
                    "source": "finanzfluss_backfill",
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
                    if (not skip_today or cur_dt < today_dt) and _can_backfill_slot(
                        snaps, ds
                    ):
                        dep_val = _depot_for_date(ds)
                        snaps[ds] = {
                            "date": ds,
                            "net_worth": round(max(0.0, run_cash + dep_val), 2),
                            "total_cash": round(max(0.0, run_cash), 2),
                            "total_depot": dep_val,
                            **_classes_for_date(ds),
                            "source": "market_reconstructed"
                            if yahoo_by_date
                            else "tx_backfill",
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
                **_classes_for_date(ds),
                "source": "finanzfluss_backfill",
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
                                **_classes_for_date(cur_ds),
                                "source": "finanzfluss_backfill",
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
