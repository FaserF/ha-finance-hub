"""Service schemas and coordinator resolvers for FinTS Banking."""

from __future__ import annotations

from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .coordinator import FinTSDataUpdateCoordinator
from .hub_coordinator import HUB_COORDINATOR_KEY, FinTSPortfolioHubCoordinator

SYNC_SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
    }
)

GET_TRANSACTIONS_SCHEMA = vol.Schema(
    {
        vol.Required("iban"): cv.string,
        vol.Optional("entry_id"): cv.string,
        vol.Optional("start_date"): cv.date,
        vol.Optional("end_date"): cv.date,
        vol.Optional("limit", default=50): cv.positive_int,
        vol.Optional("status"): cv.string,
    }
)

GET_HOLDINGS_SCHEMA = vol.Schema(
    {
        vol.Required("account"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)

IMPORT_TRANSACTIONS_SCHEMA = vol.Schema(
    {
        vol.Required("account_id"): cv.string,
        vol.Optional("source_type", default="generic_csv"): vol.In(
            ["ing_csv", "revolut_csv", "generic_csv", "json", "mt940"]
        ),
        vol.Optional("csv_content"): cv.string,
        vol.Optional("file_path"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)

UPSERT_MANUAL_ACCOUNT_SCHEMA = vol.Schema(
    {
        vol.Required("account_id"): cv.string,
        vol.Required("name"): cv.string,
        vol.Required("balance"): vol.Coerce(float),
        vol.Optional("account_type", default="girokonto"): vol.In(
            [
                "cash",
                "girokonto",
                "tagesgeld",
                "festgeld",
                "verrechnungskonto",
                "depot",
                "real_estate",
                "other",
            ]
        ),
        vol.Optional("currency", default="EUR"): cv.string,
        vol.Optional("iban", default=""): cv.string,
        vol.Optional("interest_rate"): vol.Any(vol.Coerce(float), cv.string),
        vol.Optional("entry_id"): cv.string,
    }
)

SET_CATEGORY_RULE_SCHEMA = vol.Schema(
    {
        vol.Required("pattern"): cv.string,
        vol.Required("category"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)

SET_BUDGET_SCHEMA = vol.Schema(
    {
        vol.Required("category"): cv.string,
        vol.Required("monthly_limit"): vol.Coerce(float),
        vol.Optional("entry_id"): cv.string,
    }
)

SET_ASSET_OVERRIDE_SCHEMA = vol.Schema(
    {
        vol.Required("identifier"): cv.string,
        vol.Required("asset_class"): vol.In(
            ["etf", "etc", "stock", "crypto", "other"]
        ),
        vol.Optional("entry_id"): cv.string,
    }
)

BROKER_SERVICES = (
    "trading212_get_orders",
    "trading212_get_dividends",
    "trading212_place_market_order",
    "trading212_place_limit_order",
    "trading212_cancel_order",
    "trading212_cancel_all_orders",
    "yahoo_get_quote",
    "yahoo_search_ticker",
    "yahoo_get_historical_data",
    "yahoo_get_market_overview",
    "alpaca_place_order",
    "alpaca_cancel_order",
    "alpaca_close_position",
)


def _resolve_coordinator(
    hass: HomeAssistant, entry_id: str | None
) -> FinTSDataUpdateCoordinator:
    """Resolve target FinTS coordinator by entry_id or first active entry."""
    coordinators: dict[str, Any] = {
        k: v
        for k, v in hass.data.get(DOMAIN, {}).items()
        if not k.startswith("_") and hasattr(v, "client")
    }
    if entry_id:
        coord = coordinators.get(entry_id)
        if not coord:
            raise HomeAssistantError(f"Config entry '{entry_id}' not found.")
        return coord
    if not coordinators:
        raise HomeAssistantError("No active FinTS configuration found.")
    return next(iter(coordinators.values()))


def _resolve_hub_coordinator(hass: HomeAssistant) -> FinTSPortfolioHubCoordinator:
    """Resolve the central Wealth & Portfolio Hub coordinator."""
    hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
    if hub is None:
        raise HomeAssistantError("Wealth & Portfolio Hub is not initialized.")
    return hub


def _resolve_provider_coord(
    hass: HomeAssistant, cls: type[Any], entry_id: str | None = None
) -> Any:
    domain_data = hass.data.get(DOMAIN, {})
    if entry_id:
        coord = domain_data.get(entry_id)
        if isinstance(coord, cls):
            return coord
        raise HomeAssistantError(f"Entry {entry_id} is not a {cls.__name__}")
    for coord in domain_data.values():
        if isinstance(coord, cls):
            return coord
    raise HomeAssistantError(f"No {cls.__name__} configured")
