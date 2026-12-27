"""Portfolio, net worth, accounts, X-Ray, and dividends MCP tools for Finance Hub."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import DOMAIN
from .hub_coordinator import HUB_COORDINATOR_KEY
from .portfolio_reconcile import build_canonical_accounts_list
from .providers.trading212 import Trading212Coordinator

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _hub_data(hass: HomeAssistant) -> dict[str, Any] | None:
    hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
    if hub is None or not getattr(hub, "data", None):
        return None
    return hub.data


def _snapshot_data_quality(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(snapshots)
    backfilled = sum(1 for s in snapshots if s.get("backfilled"))
    interpolated = sum(1 for s in snapshots if s.get("interpolated"))
    incomplete = sum(1 for s in snapshots if s.get("incomplete"))
    live = sum(
        1
        for s in snapshots
        if not s.get("backfilled") and not s.get("interpolated") and not s.get("incomplete")
    )
    warnings: list[str] = []
    if total == 0:
        warnings.append("No historical snapshots available.")
    else:
        if live == 0:
            warnings.append("No clean live snapshots in this range; deltas are reconstructed.")
        if interpolated > 0:
            warnings.append(f"{interpolated} of {total} snapshots were linearly interpolated across short gaps.")
        if backfilled > 0:
            warnings.append(f"{backfilled} of {total} snapshots were backfilled or market-reconstructed.")
        if incomplete > 0:
            warnings.append(f"{incomplete} of {total} snapshots are marked incomplete due to multi-day sync gaps.")
    return {
        "total_days": total,
        "live_days": live,
        "backfilled_days": backfilled,
        "interpolated_days": interpolated,
        "incomplete_days": incomplete,
        "reliable": total > 0 and live == total and incomplete == 0 and interpolated == 0,
        "warnings": warnings,
    }


def register_portfolio_tools(core: Any, hass: HomeAssistant) -> None:
    """Register net worth, accounts, holdings, X-Ray, and dividends MCP tools."""

    @core.tool(
        "finance_get_net_worth",
        "Get total net worth, depot value, cash, ETFs, stocks, crypto, ETCs, and allocation summary.",
        read_only=True,
        category="portfolio",
    )
    async def _net_worth(_args: dict[str, Any]) -> dict[str, Any]:
        data = _hub_data(hass)
        if data is None:
            return {"error": "hub_not_ready"}
        p = data.get("portfolio") or {}
        out: dict[str, Any] = {
            "total_net_worth": p.get("total_net_worth", 0),
            "total_depot": p.get("total_depot", 0),
            "total_cash": p.get("total_cash", 0),
            "etfs_total": p.get("etfs_total", 0),
            "stocks_total": p.get("stocks_total", 0),
            "crypto_total": p.get("crypto_total", 0),
            "etc_total": p.get("etc_total", 0),
            "other_total": p.get("other_total", 0),
            "daily_pnl": p.get("daily_pnl", 0),
            "daily_pnl_percent": p.get("daily_pnl_percent", 0),
            "currency": "EUR",
        }
        if p.get("reconciliation_warnings"):
            out["reconciliation_warnings"] = p["reconciliation_warnings"]
        return out

    @core.tool(
        "finance_get_net_worth_history",
        "Get daily net worth, depot, and cash history over the last N days (default 7) with EUR and % change and data quality metadata.",
        {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "default": 7},
            },
        },
        read_only=True,
        category="portfolio",
    )
    async def _net_worth_history(args: dict[str, Any]) -> dict[str, Any]:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            return {"error": "hub_not_ready"}
        days = max(1, min(int(args.get("days") or 7), 3650))
        history_store = getattr(hub, "history_store", None)
        snapshots = (
            list(history_store.get_recent_snapshots(days))
            if history_store is not None
            else []
        )
        start_date = snapshots[0].get("date") if snapshots else None
        end_date = snapshots[-1].get("date") if snapshots else None
        start_nw = float(
            (snapshots[0].get("net_worth") if snapshots[0].get("net_worth") is not None else snapshots[0].get("total_net_worth"))
            or 0.0
        ) if snapshots else 0.0
        end_nw = float(
            (snapshots[-1].get("net_worth") if snapshots[-1].get("net_worth") is not None else snapshots[-1].get("total_net_worth"))
            or 0.0
        ) if snapshots else 0.0
        start_dep = float(snapshots[0].get("total_depot") or 0.0) if snapshots else 0.0
        end_dep = float(snapshots[-1].get("total_depot") or 0.0) if snapshots else 0.0
        delta_eur = round(end_nw - start_nw, 2)
        delta_pct = round((delta_eur / start_nw) * 100, 2) if start_nw else 0.0
        dep_delta_eur = round(end_dep - start_dep, 2)
        dep_delta_pct = round((dep_delta_eur / start_dep) * 100, 2) if start_dep else 0.0
        return {
            "days_requested": days,
            "count": len(snapshots),
            "currency": "EUR",
            "start_date": start_date,
            "end_date": end_date,
            "start_net_worth": round(start_nw, 2),
            "end_net_worth": round(end_nw, 2),
            "delta_eur": delta_eur,
            "delta_pct": delta_pct,
            "start_depot": round(start_dep, 2),
            "end_depot": round(end_dep, 2),
            "depot_delta_eur": dep_delta_eur,
            "depot_delta_pct": dep_delta_pct,
            "data_quality": _snapshot_data_quality(snapshots),
            "snapshots": snapshots,
        }

    @core.tool(
        "finance_get_accounts",
        "List all linked bank, cash, and broker accounts (deduplicated canonical list) with current balances and types.",
        read_only=True,
        category="portfolio",
    )
    async def _accounts(_args: dict[str, Any]) -> dict[str, Any]:
        data = _hub_data(hass)
        if data is None:
            return {"error": "hub_not_ready"}
        p = data.get("portfolio") or {}
        accts = build_canonical_accounts_list(p)
        out: dict[str, Any] = {"count": len(accts), "accounts": accts}
        if p.get("reconciliation_warnings"):
            out["reconciliation_warnings"] = p["reconciliation_warnings"]
        return out

    @core.tool(
        "finance_get_portfolio_holdings",
        "List all depot positions across FinTS, Trade Republic, Trading 212, Alpaca, and Finanzfluss.",
        {
            "type": "object",
            "properties": {
                "asset_class": {"type": "string"},
                "limit": {"type": "integer", "default": 200},
            },
        },
        read_only=True,
        category="portfolio",
    )
    async def _holdings(args: dict[str, Any]) -> dict[str, Any]:
        data = _hub_data(hass)
        if data is None:
            return {"error": "hub_not_ready"}
        p = data.get("portfolio") or {}
        positions = list(p.get("all_positions") or [])
        cls_filter = str(args.get("asset_class") or "").strip().lower()
        if cls_filter:
            positions = [
                pos
                for pos in positions
                if str(pos.get("asset_class") or "").lower() == cls_filter
            ]
        limit = max(1, min(int(args.get("limit") or 200), 500))
        return {"count": len(positions), "positions": positions[:limit]}

    @core.tool(
        "finance_get_portfolio_xray",
        "Get portfolio X-Ray analysis (sector/region/currency breakdown, TER, TWROR metrics).",
        read_only=True,
        category="portfolio",
    )
    async def _xray(_args: dict[str, Any]) -> dict[str, Any]:
        data = _hub_data(hass)
        if data is None:
            return {"error": "hub_not_ready"}
        return {
            "xray": data.get("xray") or {},
            "portfolio_history_points": len(data.get("portfolio_history") or []),
        }

    @core.tool(
        "finance_get_dividends",
        "Fetch recent dividends from Trading 212 (if configured) and aggregated hub analytics.",
        {"type": "object", "properties": {"limit": {"type": "integer", "default": 50}}},
        read_only=True,
        category="portfolio",
    )
    async def _dividends(args: dict[str, Any]) -> dict[str, Any]:
        limit = max(1, min(int(args.get("limit") or 50), 50))
        results: list[dict[str, Any]] = []
        for k, v in hass.data.get(DOMAIN, {}).items():
            if not k.startswith("_") and isinstance(v, Trading212Coordinator):
                res = await v.client.get_dividends(limit=limit)
                results.append({"entry_id": k, "env": v.client.env, "dividends": res})
        data = _hub_data(hass) or {}
        plus = data.get("plus") or data.get("plus_analytics") or {}
        hub_divs = (
            plus.get("dividend_interest_calendar")
            or plus.get("dividend_calendar")
            or plus.get("dividends")
            or {}
        )
        return {"providers": results, "hub_dividends": hub_divs}
