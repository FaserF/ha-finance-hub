"""Unit tests for the opt-in Finance Hub MCP server, trading gate, and market tools."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.finance_hub.const import (
    CONF_MCP_ALLOW_TRADING,
    CONF_MCP_API_TOKEN,
    CONF_MCP_ENABLED,
    CONF_MCP_READ_ONLY,
    DOMAIN,
)
from custom_components.finance_hub.hub_coordinator import HUB_COORDINATOR_KEY
from custom_components.finance_hub.mcp_server import (
    _is_trading_allowed,
    _resolve_mcp_config,
    build_finance_hub_mcp_core,
)


def _fake_hass(
    *, allow_trading: bool = False, read_only: bool = False
) -> SimpleNamespace:
    hub = SimpleNamespace(
        data={
            "portfolio": {
                "total_net_worth": 50000.0,
                "total_depot": 35000.0,
                "total_cash": 15000.0,
                "etfs_total": 25000.0,
                "stocks_total": 10000.0,
                "crypto_total": 0.0,
                "positions": [{"symbol": "IWDA.AS", "asset_class": "etf"}],
            },
            "analytics": {
                "monthly_income": 4000.0,
                "monthly_expenses": 2200.0,
                "savings_rate_pct": 45.0,
            },
            "transactions": [
                {
                    "date": "2026-12-01",
                    "purpose": "Rent",
                    "category": "housing",
                    "amount": -1200.0,
                }
            ],
            "accounts": [{"account_id": "g1", "balance": 15000.0}],
        },
        async_recompute=AsyncMock(),
    )
    entry = SimpleNamespace(
        data={
            CONF_MCP_ENABLED: True,
            CONF_MCP_API_TOKEN: "fin-tok",
            CONF_MCP_READ_ONLY: read_only,
            CONF_MCP_ALLOW_TRADING: allow_trading,
        },
        options={},
    )
    return SimpleNamespace(
        data={DOMAIN: {HUB_COORDINATOR_KEY: hub}},
        config_entries=SimpleNamespace(async_entries=lambda _d: [entry]),
        services=SimpleNamespace(async_call=AsyncMock()),
    )


@pytest.mark.asyncio
async def test_finance_hub_mcp_tools_and_trading_guard() -> None:
    hass = _fake_hass(allow_trading=False)
    cfg = _resolve_mcp_config(hass)  # type: ignore[arg-type]
    assert cfg.enabled is True
    assert cfg.api_token == "fin-tok"
    assert _is_trading_allowed(hass) is False  # type: ignore[arg-type]

    core = build_finance_hub_mcp_core(hass)  # type: ignore[arg-type]
    nw = await core.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "finance_get_net_worth"},
        }
    )
    assert json.loads(nw["result"]["content"][0]["text"])["total_net_worth"] == 50000.0  # type: ignore[index]

    # Trading order must be blocked when mcp_allow_trading is False
    blocked = await core.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "finance_t212_place_market_order",
                "arguments": {"ticker": "AAPL_US_EQ", "quantity": 1},
            },
        }
    )
    assert blocked["result"]["isError"] is True  # type: ignore[index]
    assert "mcp_allow_trading" in blocked["result"]["content"][0]["text"]  # type: ignore[index]

    # Market quote tool delegates to Yahoo provider
    with (
        patch(
            "custom_components.finance_hub.mcp_tools_market_trade.async_get_clientsession",
            return_value=object(),
        ),
        patch(
            "custom_components.finance_hub.mcp_tools_market_trade.async_fetch_yahoo_quote_and_chart",
            new=AsyncMock(
                return_value={"symbol": "^GDAXI", "price": 21000.5, "currency": "EUR"}
            ),
        ),
    ):
        quote_res = await core.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "finance_get_quote",
                    "arguments": {"symbol": "^GDAXI"},
                },
            }
        )
        assert json.loads(quote_res["result"]["content"][0]["text"])["price"] == 21000.5  # type: ignore[index]
