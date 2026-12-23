"""Trading 212 write/query and native Yahoo Finance HA service handlers."""

from __future__ import annotations

from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .providers.trading212 import Trading212Coordinator
from .providers.yahoo import (
    async_fetch_yahoo_historical,
    async_fetch_yahoo_market_overview,
    async_fetch_yahoo_quote_and_chart,
    async_search_yahoo_tickers,
)
from .services_schemas import _resolve_provider_coord


def register_market_and_trade_services(hass: HomeAssistant) -> None:
    """Register Trading 212 order/dividend and native Yahoo Finance services."""

    async def async_handle_t212_get_orders(call: ServiceCall) -> dict[str, Any]:
        coord = _resolve_provider_coord(
            hass, Trading212Coordinator, call.data.get("entry_id")
        )
        return {"env": coord.client.env, "orders": await coord.client.get_orders()}

    async def async_handle_t212_get_dividends(call: ServiceCall) -> dict[str, Any]:
        coord = _resolve_provider_coord(
            hass, Trading212Coordinator, call.data.get("entry_id")
        )
        return await coord.client.get_dividends(limit=int(call.data.get("limit", 50)))

    async def async_handle_t212_place_market(call: ServiceCall) -> dict[str, Any]:
        coord = _resolve_provider_coord(
            hass, Trading212Coordinator, call.data.get("entry_id")
        )
        res = await coord.client.place_market_order(
            str(call.data["ticker"]),
            float(call.data["quantity"]),
            confirm_live=bool(call.data.get("confirm_live", False)),
        )
        await coord.async_request_refresh()
        return {"ok": True, "order": res}

    async def async_handle_t212_place_limit(call: ServiceCall) -> dict[str, Any]:
        coord = _resolve_provider_coord(
            hass, Trading212Coordinator, call.data.get("entry_id")
        )
        res = await coord.client.place_limit_order(
            str(call.data["ticker"]),
            float(call.data["quantity"]),
            float(call.data["limit_price"]),
            time_validity=str(call.data.get("time_validity", "DAY")),
            confirm_live=bool(call.data.get("confirm_live", False)),
        )
        await coord.async_request_refresh()
        return {"ok": True, "order": res}

    async def async_handle_yahoo_quote(call: ServiceCall) -> dict[str, Any]:
        res = await async_fetch_yahoo_quote_and_chart(
            async_get_clientsession(hass),
            str(call.data["symbol"]),
            range_str=str(call.data.get("range", "5d")),
        )
        return res or {"error": "symbol_not_found", "symbol": call.data["symbol"]}

    async def async_handle_yahoo_search(call: ServiceCall) -> dict[str, Any]:
        return {
            "results": await async_search_yahoo_tickers(
                async_get_clientsession(hass),
                str(call.data["query"]),
                limit=int(call.data.get("limit", 10)),
            )
        }

    async def async_handle_yahoo_historical(call: ServiceCall) -> dict[str, Any]:
        res = await async_fetch_yahoo_historical(
            async_get_clientsession(hass),
            str(call.data["symbol"]),
            period=str(call.data.get("period", "1mo")),
            interval=str(call.data.get("interval", "1d")),
        )
        return res or {"error": "symbol_not_found", "symbol": call.data["symbol"]}

    async def async_handle_yahoo_overview(call: ServiceCall) -> dict[str, Any]:
        return {
            "quotes": await async_fetch_yahoo_market_overview(
                async_get_clientsession(hass), call.data.get("symbols")
            )
        }

    hass.services.async_register(
        DOMAIN,
        "trading212_get_orders",
        async_handle_t212_get_orders,
        schema=vol.Schema({vol.Optional("entry_id"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "trading212_get_dividends",
        async_handle_t212_get_dividends,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Optional("limit", default=50): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=50)
                ),
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "trading212_place_market_order",
        async_handle_t212_place_market,
        schema=vol.Schema(
            {
                vol.Required("ticker"): cv.string,
                vol.Required("quantity"): vol.Coerce(float),
                vol.Optional("entry_id"): cv.string,
                vol.Optional("confirm_live", default=False): cv.boolean,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "trading212_place_limit_order",
        async_handle_t212_place_limit,
        schema=vol.Schema(
            {
                vol.Required("ticker"): cv.string,
                vol.Required("quantity"): vol.Coerce(float),
                vol.Required("limit_price"): vol.Coerce(float),
                vol.Optional("time_validity", default="DAY"): vol.In(
                    ["DAY", "GOOD_TILL_CANCEL"]
                ),
                vol.Optional("entry_id"): cv.string,
                vol.Optional("confirm_live", default=False): cv.boolean,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "yahoo_get_quote",
        async_handle_yahoo_quote,
        schema=vol.Schema(
            {
                vol.Required("symbol"): cv.string,
                vol.Optional("range", default="5d"): cv.string,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "yahoo_search_ticker",
        async_handle_yahoo_search,
        schema=vol.Schema(
            {
                vol.Required("query"): cv.string,
                vol.Optional("limit", default=10): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=25)
                ),
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "yahoo_get_historical_data",
        async_handle_yahoo_historical,
        schema=vol.Schema(
            {
                vol.Required("symbol"): cv.string,
                vol.Optional("period", default="1mo"): cv.string,
                vol.Optional("interval", default="1d"): cv.string,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "yahoo_get_market_overview",
        async_handle_yahoo_overview,
        schema=vol.Schema(
            {vol.Optional("symbols"): vol.All(cv.ensure_list, [cv.string])}
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
