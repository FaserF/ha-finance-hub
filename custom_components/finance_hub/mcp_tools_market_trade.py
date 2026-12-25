"""Yahoo Finance market data and opt-in Trading 212 order MCP tools for Finance Hub."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .providers.trading212 import Trading212Coordinator
from .providers.yahoo import (
    async_fetch_yahoo_historical,
    async_fetch_yahoo_market_overview,
    async_fetch_yahoo_quote_and_chart,
    async_search_yahoo_tickers,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _find_t212(
    hass: HomeAssistant, entry_id: str | None = None
) -> Trading212Coordinator | None:
    entries = hass.data.get(DOMAIN, {})
    if entry_id and isinstance(entries.get(entry_id), Trading212Coordinator):
        return entries[entry_id]
    for k, v in entries.items():
        if not k.startswith("_") and isinstance(v, Trading212Coordinator):
            return v
    return None


def register_market_and_trading_tools(
    core: Any,
    hass: HomeAssistant,
    *,
    is_trading_allowed: Callable[[], bool],
) -> None:
    """Register native Yahoo Finance market tools and gated Trading 212 order tools."""

    @core.tool(
        "finance_get_quote",
        "Get current stock, ETF, crypto, FX, or index quote from Yahoo Finance (replaces legacy finance MCP).",
        {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "Ticker, ISIN, or search term (e.g. ^GDAXI, AAPL, IWDA.AS)",
                },
                "range": {"type": "string", "default": "5d"},
            },
            "required": ["symbol"],
        },
        read_only=True,
        category="market",
    )
    async def _get_quote(args: dict[str, Any]) -> dict[str, Any]:
        session = async_get_clientsession(hass)
        res = await async_fetch_yahoo_quote_and_chart(
            session,
            str(args["symbol"]),
            range_str=str(args.get("range") or "5d"),
        )
        if res is None:
            return {"error": "symbol_not_found", "symbol": args["symbol"]}
        return res

    @core.tool(
        "finance_search_ticker",
        "Search Yahoo Finance ticker symbols by company name, WKN, or ISIN.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
        read_only=True,
        category="market",
    )
    async def _search_ticker(args: dict[str, Any]) -> dict[str, Any]:
        session = async_get_clientsession(hass)
        results = await async_search_yahoo_tickers(
            session, str(args["query"]), limit=int(args.get("limit") or 10)
        )
        return {"query": args["query"], "results": results}

    @core.tool(
        "finance_get_historical_data",
        "Fetch historical OHLCV price bars from Yahoo Finance.",
        {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "period": {"type": "string", "default": "1mo"},
                "interval": {"type": "string", "default": "1d"},
            },
            "required": ["symbol"],
        },
        read_only=True,
        category="market",
    )
    async def _historical(args: dict[str, Any]) -> dict[str, Any]:
        session = async_get_clientsession(hass)
        res = await async_fetch_yahoo_historical(
            session,
            str(args["symbol"]),
            period=str(args.get("period") or "1mo"),
            interval=str(args.get("interval") or "1d"),
        )
        if res is None:
            return {"error": "symbol_not_found", "symbol": args["symbol"]}
        return res

    @core.tool(
        "finance_get_market_overview",
        "Get market overview across DAX, S&P 500, Nasdaq, MSCI World, Gold, Bitcoin, and EUR/USD.",
        {
            "type": "object",
            "properties": {"symbols": {"type": "array", "items": {"type": "string"}}},
        },
        read_only=True,
        category="market",
    )
    async def _overview(args: dict[str, Any]) -> dict[str, Any]:
        session = async_get_clientsession(hass)
        syms = args.get("symbols") if isinstance(args.get("symbols"), list) else None
        return {"quotes": await async_fetch_yahoo_market_overview(session, syms)}

    @core.tool(
        "finance_t212_get_orders",
        "List open Trading 212 orders.",
        {"type": "object", "properties": {"entry_id": {"type": "string"}}},
        read_only=True,
        category="trading212",
    )
    async def _t212_orders(args: dict[str, Any]) -> dict[str, Any]:
        coord = _find_t212(hass, args.get("entry_id"))
        if coord is None:
            return {"error": "trading212_not_configured"}
        return {"env": coord.client.env, "orders": await coord.client.get_orders()}

    def _require_trading() -> None:
        if not is_trading_allowed():
            raise PermissionError(
                "Trading 212 write orders are disabled. Enable 'mcp_allow_trading' in Finance Hub options."
            )

    @core.tool(
        "finance_t212_place_market_order",
        "[REAL MONEY TRADE] Place a Trading 212 market order (requires mcp_allow_trading=true and confirm_live=true for live).",
        {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "quantity": {
                    "type": "number",
                    "description": "Positive to buy, negative to sell",
                },
                "confirm_live": {"type": "boolean", "default": False},
                "entry_id": {"type": "string"},
            },
            "required": ["ticker", "quantity"],
        },
        read_only=False,
        category="trading212",
    )
    async def _t212_market(args: dict[str, Any]) -> dict[str, Any]:
        _require_trading()
        coord = _find_t212(hass, args.get("entry_id"))
        if coord is None:
            return {"error": "trading212_not_configured"}
        res = await coord.client.place_market_order(
            str(args["ticker"]),
            float(args["quantity"]),
            confirm_live=bool(args.get("confirm_live", False)),
        )
        await coord.async_request_refresh()
        return {"ok": True, "order": res}

    @core.tool(
        "finance_t212_place_limit_order",
        "[REAL MONEY TRADE] Place a Trading 212 limit order (requires mcp_allow_trading=true and confirm_live=true for live).",
        {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "quantity": {"type": "number"},
                "limit_price": {"type": "number"},
                "time_validity": {
                    "type": "string",
                    "enum": ["DAY", "GOOD_TILL_CANCEL"],
                    "default": "DAY",
                },
                "confirm_live": {"type": "boolean", "default": False},
                "entry_id": {"type": "string"},
            },
            "required": ["ticker", "quantity", "limit_price"],
        },
        read_only=False,
        category="trading212",
    )
    async def _t212_limit(args: dict[str, Any]) -> dict[str, Any]:
        _require_trading()
        coord = _find_t212(hass, args.get("entry_id"))
        if coord is None:
            return {"error": "trading212_not_configured"}
        res = await coord.client.place_limit_order(
            str(args["ticker"]),
            float(args["quantity"]),
            float(args["limit_price"]),
            time_validity=str(args.get("time_validity") or "DAY"),
            confirm_live=bool(args.get("confirm_live", False)),
        )
        await coord.async_request_refresh()
        return {"ok": True, "order": res}

    @core.tool(
        "finance_t212_cancel_order",
        "[REAL MONEY TRADE] Cancel an open Trading 212 order (requires mcp_allow_trading=true and confirm_live=true for live).",
        {
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "confirm_live": {"type": "boolean", "default": False},
                "entry_id": {"type": "string"},
            },
            "required": ["order_id"],
        },
        read_only=False,
        category="trading212",
    )
    async def _t212_cancel(args: dict[str, Any]) -> dict[str, Any]:
        _require_trading()
        coord = _find_t212(hass, args.get("entry_id"))
        if coord is None:
            return {"error": "trading212_not_configured"}
        await coord.client.cancel_order(
            str(args["order_id"]),
            confirm_live=bool(args.get("confirm_live", False)),
        )
        await coord.async_request_refresh()
        return {"ok": True, "cancelled": str(args["order_id"])}

    @core.tool(
        "finance_alpaca_place_order",
        "[REAL MONEY TRADE] Place an Alpaca order (requires mcp_allow_trading=true and confirm_live=true for live).",
        {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "side": {"type": "string", "enum": ["buy", "sell"]},
                "order_type": {"type": "string", "enum": ["market", "limit", "stop", "stop_limit"], "default": "market"},
                "time_in_force": {"type": "string", "enum": ["day", "gtc", "ioc", "fok"], "default": "day"},
                "qty": {"type": "number"},
                "notional": {"type": "number"},
                "limit_price": {"type": "number"},
                "stop_price": {"type": "number"},
                "confirm_live": {"type": "boolean", "default": False},
                "entry_id": {"type": "string"},
            },
            "required": ["symbol", "side"],
        },
        read_only=False,
        category="alpaca",
    )
    async def _alpaca_place(args: dict[str, Any]) -> dict[str, Any]:
        _require_trading()
        allowed = ("entry_id", "symbol", "side", "order_type", "time_in_force", "qty", "notional", "limit_price", "stop_price", "confirm_live")
        payload = {k: args[k] for k in allowed if k in args}
        payload.setdefault("order_type", "market")
        payload.setdefault("time_in_force", "day")
        await hass.services.async_call(DOMAIN, "alpaca_place_order", payload, blocking=True)
        return {"ok": True, "symbol": payload.get("symbol"), "side": payload.get("side")}

    @core.tool(
        "finance_alpaca_cancel_order",
        "[REAL MONEY TRADE] Cancel an open Alpaca order (requires mcp_allow_trading=true and confirm_live=true for live).",
        {
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "confirm_live": {"type": "boolean", "default": False},
                "entry_id": {"type": "string"},
            },
            "required": ["order_id"],
        },
        read_only=False,
        category="alpaca",
    )
    async def _alpaca_cancel(args: dict[str, Any]) -> dict[str, Any]:
        _require_trading()
        allowed = ("entry_id", "order_id", "confirm_live")
        payload = {k: args[k] for k in allowed if k in args}
        await hass.services.async_call(DOMAIN, "alpaca_cancel_order", payload, blocking=True)
        return {"ok": True, "cancelled": str(args["order_id"])}

    @core.tool(
        "finance_alpaca_close_position",
        "[REAL MONEY TRADE] Close an open Alpaca position (requires mcp_allow_trading=true and confirm_live=true for live).",
        {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "qty": {"type": "number"},
                "percentage": {"type": "number"},
                "confirm_live": {"type": "boolean", "default": False},
                "entry_id": {"type": "string"},
            },
            "required": ["symbol"],
        },
        read_only=False,
        category="alpaca",
    )
    async def _alpaca_close(args: dict[str, Any]) -> dict[str, Any]:
        _require_trading()
        allowed = ("entry_id", "symbol", "qty", "percentage", "confirm_live")
        payload = {k: args[k] for k in allowed if k in args}
        await hass.services.async_call(DOMAIN, "alpaca_close_position", payload, blocking=True)
        return {"ok": True, "closed": str(args["symbol"])}
