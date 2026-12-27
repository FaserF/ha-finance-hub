"""Opt-in Streamable HTTP MCP endpoint for Finance Hub (/api/finance_hub/mcp)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

try:
    from faserf_ha_templates.mcp_core import McpServerCore
    from faserf_ha_templates.mcp_server_base import (
        HaMcpConfig,
        async_register_ha_mcp_view,
    )

    _MCP_AVAILABLE = True
except ImportError:
    McpServerCore = None  # type: ignore[assignment,misc]
    HaMcpConfig = None  # type: ignore[assignment,misc]
    async_register_ha_mcp_view = None  # type: ignore[assignment]
    _MCP_AVAILABLE = False

_LOGGER = logging.getLogger(__name__)

from .const import (
    CONF_MCP_ALLOW_TRADING,
    CONF_MCP_API_TOKEN,
    CONF_MCP_ENABLED,
    CONF_MCP_READ_ONLY,
    DOMAIN,
)
from .mcp_tools_banking import register_banking_tools
from .mcp_tools_market_trade import register_market_and_trading_tools
from .mcp_tools_portfolio import register_portfolio_tools

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _merged_mcp_opts(hass: HomeAssistant) -> dict[str, Any]:
    for entry in hass.config_entries.async_entries(DOMAIN):
        merged = {**entry.data, **entry.options}
        if merged.get(CONF_MCP_ENABLED):
            return merged
    return {}


def _resolve_mcp_config(hass: HomeAssistant) -> HaMcpConfig:
    opts = _merged_mcp_opts(hass)
    if not opts:
        return HaMcpConfig(enabled=False, api_token="", read_only=False)
    return HaMcpConfig(
        enabled=True,
        api_token=str(opts.get(CONF_MCP_API_TOKEN) or "").strip(),
        read_only=bool(opts.get(CONF_MCP_READ_ONLY, False)),
    )


def _is_trading_allowed(hass: HomeAssistant) -> bool:
    opts = _merged_mcp_opts(hass)
    return (
        bool(opts.get(CONF_MCP_ENABLED, False))
        and not bool(opts.get(CONF_MCP_READ_ONLY, False))
        and bool(opts.get(CONF_MCP_ALLOW_TRADING, False))
    )


def build_finance_hub_mcp_core(hass: HomeAssistant) -> McpServerCore:
    """Build the unified Finance Hub McpServerCore."""
    core = McpServerCore(
        server_name="finance-hub",
        server_version="1.0.0",
        instructions=(
            "Finance Hub MCP server: net worth, accounts, portfolio holdings, X-Ray, dividends, "
            "transactions, cashflow, recurring payments, AI insights, sync, native Yahoo Finance "
            "quotes/search/history/market overview, and opt-in Trading 212 order management."
        ),
    )
    register_portfolio_tools(core, hass)
    register_banking_tools(core, hass)
    register_market_and_trading_tools(
        core, hass, is_trading_allowed=lambda: _is_trading_allowed(hass)
    )
    return core


def async_setup_mcp_server(hass: HomeAssistant) -> None:
    """Idempotently register the opt-in /api/finance_hub/mcp view."""
    if not _MCP_AVAILABLE:
        _LOGGER.debug(
            "Optional faserf_ha_templates MCP server module unavailable; skipping /api/finance_hub/mcp"
        )
        return
    if not hasattr(hass, "http"):
        return
    core = build_finance_hub_mcp_core(hass)
    async_register_ha_mcp_view(hass, DOMAIN, core, lambda: _resolve_mcp_config(hass))
