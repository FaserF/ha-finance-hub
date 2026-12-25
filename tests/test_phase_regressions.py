"""Regression tests for Phase 3–4 fixes: MCP key mismatches, LLM API, redaction, AI doc match, Informer."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from faserf_ha_templates.mcp_core import McpServerCore

from custom_components.finance_hub import llm_api
from custom_components.finance_hub.const import DOMAIN
from custom_components.finance_hub.helpers import mask_sensitive_data
from custom_components.finance_hub.hub_coordinator import HUB_COORDINATOR_KEY
from custom_components.finance_hub.mcp_tools_banking import register_banking_tools
from custom_components.finance_hub.mcp_tools_market_trade import (
    register_market_and_trading_tools,
)
from custom_components.finance_hub.mcp_tools_portfolio import register_portfolio_tools
from custom_components.finance_hub.paperless_reconcile import (
    async_reconcile_invoices_with_ai,
)
from custom_components.finance_hub.plus_features import compute_plus_analytics
from custom_components.finance_hub.providers.informer import parse_informer_html


def _sample_hub() -> SimpleNamespace:
    return SimpleNamespace(
        data={
            "portfolio": {
                "total_net_worth": 50000.0,
                "total_depot": 40000.0,
                "total_cash": 10000.0,
                "cash_accounts": [{"id": "c1", "name": "Giro", "balance": 10000.0}],
                "konten_list": [{"id": "c1", "name": "Giro", "balance": 10000.0}],
                "depots_list": [{"id": "d1", "name": "Broker", "balance": 40000.0}],
                "all_positions": [{"isin": "IE00B4L5Y983", "name": "MSCI World", "asset_class": "etf"}],
            },
            "analytics": {
                "monthly_income": 4000.0,
                "monthly_expenses": 2200.0,
                "monthly_savings_rate": 45.0,
                "by_category": {"Groceries": 400.0},
                "budget_buckets": {"Groceries": {"limit": 500.0, "spent": 400.0}},
                "subscriptions": [{"name": "Cloud", "amount": 10.0}],
                "recurring_rules": [{"name": "Rent", "amount": 1200.0}],
            },
            "plus": {"dividend_calendar": {"total_received": 123.45}},
        },
        history_store=SimpleNamespace(data={"ai_insights": {"summary": "Healthy savings rate"}}),
    )


def test_mask_sensitive_data_redacts_new_provider_tokens() -> None:
    raw = {
        "ff_access_token": "secret-ff",
        "wapi_access_token": "secret-wapi",
        "passcode": "998877",
        "public_note": "ok",
    }
    masked = mask_sensitive_data(raw)
    assert masked["ff_access_token"] == "***REDACTED***"
    assert masked["wapi_access_token"] == "***REDACTED***"
    assert masked["passcode"] == "***REDACTED***"
    assert masked["public_note"] == "ok"


@pytest.mark.asyncio
async def test_mcp_portfolio_and_banking_tools_return_live_keys() -> None:
    hass = MagicMock()
    hass.data = {DOMAIN: {HUB_COORDINATOR_KEY: _sample_hub()}}
    core = McpServerCore("finance_hub", "2.2.2")
    register_portfolio_tools(core, hass)
    register_banking_tools(core, hass)

    async def _call(name: str, args: dict | None = None) -> dict:
        import json

        res = await core.handle_jsonrpc(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args or {}}}
        )
        assert res is not None and res["result"]["isError"] is False  # type: ignore[index]
        return json.loads(res["result"]["content"][0]["text"])  # type: ignore[index]

    accts = await _call("finance_get_accounts")
    assert accts["count"] == 2  # deduplicated c1 + d1

    holdings = await _call("finance_get_portfolio_holdings", {"asset_class": "etf"})
    assert holdings["count"] == 1
    assert holdings["positions"][0]["isin"] == "IE00B4L5Y983"

    divs = await _call("finance_get_dividends")
    assert divs["hub_dividends"]["total_received"] == 123.45

    cf = await _call("finance_get_cashflow_summary")
    assert cf["monthly_savings_rate"] == 45.0
    assert cf["by_category"]["Groceries"] == 400.0
    assert "Groceries" in cf["budget_buckets"]

    rec = await _call("finance_get_recurring_payments")
    assert len(rec["subscriptions"]) == 1
    assert len(rec["recurring_rules"]) == 1
    assert len(rec["recurring"]) == 2

    ins = await _call("finance_get_ai_insights")
    assert ins["ai_insights"]["summary"] == "Healthy savings rate"


@pytest.mark.asyncio
async def test_mcp_alpaca_tools_registered_and_gated() -> None:
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    hass.services.async_call = AsyncMock()
    core = McpServerCore("finance_hub", "2.2.2")
    register_market_and_trading_tools(core, hass, is_trading_allowed=lambda: True)

    res = await core.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "finance_alpaca_place_order",
                "arguments": {"symbol": "AAPL", "side": "buy", "qty": 1, "confirm_live": False},
            },
        }
    )
    assert res is not None and res["result"]["isError"] is False  # type: ignore[index]
    hass.services.async_call.assert_awaited_once()


def test_plus_features_uses_ttwror_pct_and_drops_math_e() -> None:
    res = compute_plus_analytics(
        portfolio={"total_net_worth": 10000.0, "total_cash": 2000.0},
        analytics={"monthly_income": 3000.0, "monthly_expenses": 1500.0, "monthly_series": []},
        xray={"performance": {"ttwror_pct": 12.5}},
        transactions=[],
        manual_accounts={},
        goals=[],
        snapshots=[{"date": "2026-01-01", "value": 9000.0}, {"date": "2026-12-31", "value": 10000.0}],
    )
    assert res["benchmarks"][0]["alpha_pct"] == pytest.approx(12.5 - res["benchmarks"][0]["period_pct"], abs=0.05)


def test_informer_parses_breakdowns() -> None:
    html = (
        '<title>Demo ETF | IE00B4L5Y983 | A0RPWH</title>'
        '<script id="__NUXT_DATA__">'
        '[{"totalExpenseRatio": 1, "isin": 2, "countries": 3, "sectors": 5}, 0.2, "IE00B4L5Y983", '
        '[4], {"name": 6, "weight": 7}, [8], "USA", 70.5, {"name": 9, "weight": 10}, "Tech", 25.0]'
        '</script>'
    )
    parsed = parse_informer_html(html, "https://www.finanzfluss.de/informer/etf/ie00b4l5y983/")
    assert parsed is not None
    assert parsed["ter"] == 0.2
    assert parsed["countries"] == {"USA": 70.5}
    assert parsed["sectors"] == {"Tech": 25.0}


@pytest.mark.asyncio
async def test_paperless_ai_fallback_matching() -> None:
    store = SimpleNamespace(
        get_all_transactions=lambda: [
            {"id": "tx1", "account_id": "giro", "date": "2026-03-01", "amount": -49.99, "applicant_name": "XYZ Store", "purpose": "POS"}
        ],
        upsert_transactions=MagicMock(),
        remove_transactions=MagicMock(),
    )
    inv = [{"paperless_doc_id": 99, "paperless_url": "https://p/99", "date": "2026-03-02", "amount": -49.99, "merchant": "Completely Different", "title": "Invoice", "payment_method": "card", "currency": "EUR"}]
    with patch("custom_components.finance_hub.ai_insights.async_ai_match_document", new=AsyncMock(return_value=store.get_all_transactions()[0])):
        stats = await async_reconcile_invoices_with_ai(MagicMock(), "conversation.ha", inv, store)
    assert stats["ai_matched"] == 1
    assert store.upsert_transactions.called


def test_llm_api_rebranded_symbol_exists() -> None:
    assert callable(llm_api.async_setup_llm_api)
