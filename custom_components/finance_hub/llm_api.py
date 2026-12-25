"""Runtime-guarded read-only LLM API for Finance & Banking Hub (HA 2026.12+)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import callback

from .const import DOMAIN
from .hub_coordinator import HUB_COORDINATOR_KEY

if TYPE_CHECKING:
    from homeassistant.core import CALLBACK_TYPE, HomeAssistant

DATA_LLM_UNLOAD = f"{DOMAIN}_llm_unload"
DATA_LLM_REFS = f"{DOMAIN}_llm_refs"
DATA_LLM_LOCK = f"{DOMAIN}_llm_lock"


def _is_supported() -> bool:
    try:
        from homeassistant.helpers import llm
    except ImportError:
        return False
    return hasattr(llm, "ToolResult")


def _hub_data(hass: HomeAssistant) -> dict[str, Any] | None:
    hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
    if hub is None or not getattr(hub, "data", None):
        return None
    return hub.data


async def async_setup_llm_api(hass: HomeAssistant) -> CALLBACK_TYPE | None:
    """Register ref-counted read-only Finance & Banking Hub LLM API."""
    if not _is_supported():
        return None
    from homeassistant.helpers import llm

    class _NetWorthTool(llm.Tool):
        name = "finance_hub_get_net_worth"
        description = "Get total net worth, depot, cash, ETF, stock, and crypto totals."
        parameters: Any = vol.Schema({})

        async def async_call(
            self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
        ) -> Any:
            data = _hub_data(hass)
            if data is None:
                return {"error": "not_ready"}
            p = data.get("portfolio", {})
            return {
                "total_net_worth": p.get("total_net_worth", 0),
                "total_depot": p.get("total_depot", 0),
                "total_cash": p.get("total_cash", 0),
                "etfs_total": p.get("etfs_total", 0),
                "stocks_total": p.get("stocks_total", 0),
                "crypto_total": p.get("crypto_total", 0),
            }

    class _CashflowTool(llm.Tool):
        name = "finance_hub_get_cashflow_summary"
        description = "Get monthly income, expenses, savings rate, and categories summary."
        parameters: Any = vol.Schema({})

        async def async_call(
            self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
        ) -> Any:
            data = _hub_data(hass)
            if data is None:
                return {"error": "not_ready"}
            a = data.get("analytics", {})
            return {
                "monthly_income": a.get("monthly_income", 0),
                "monthly_expenses": a.get("monthly_expenses", 0),
                "monthly_savings_rate": a.get("monthly_savings_rate", 0),
                "by_category": a.get("by_category", {}),
            }

    class _AccountsTool(llm.Tool):
        name = "finance_hub_get_accounts"
        description = "List linked bank, cash, and broker accounts with current balances."
        parameters: Any = vol.Schema({})

        async def async_call(
            self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
        ) -> Any:
            data = _hub_data(hass)
            if data is None:
                return {"error": "not_ready"}
            p = data.get("portfolio", {})
            seen: set[str] = set()
            accts: list[dict[str, Any]] = []
            for key in ("cash_accounts", "konten_list", "depots_list"):
                for item in p.get(key) or []:
                    if not isinstance(item, dict):
                        continue
                    ident = str(item.get("id") or item.get("account_id") or item.get("iban") or item.get("name") or "")
                    if ident and ident in seen:
                        continue
                    if ident:
                        seen.add(ident)
                    accts.append(item)
            return {"count": len(accts), "accounts": accts}

    class _HoldingsTool(llm.Tool):
        name = "finance_hub_get_portfolio_holdings"
        description = "List consolidated depot positions across all configured brokers."
        parameters: Any = vol.Schema({vol.Optional("limit", default=100): int})

        async def async_call(
            self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
        ) -> Any:
            data = _hub_data(hass)
            if data is None:
                return {"error": "not_ready"}
            limit = max(1, min(int((tool_input.tool_args or {}).get("limit") or 100), 500))
            positions = list((data.get("portfolio") or {}).get("all_positions") or [])
            return {"count": len(positions), "positions": positions[:limit]}

    class _BudgetsTool(llm.Tool):
        name = "finance_hub_get_budgets"
        description = "Get active monthly budget buckets and spending status."
        parameters: Any = vol.Schema({})

        async def async_call(
            self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
        ) -> Any:
            data = _hub_data(hass)
            if data is None:
                return {"error": "not_ready"}
            a = data.get("analytics", {})
            return {"budget_buckets": a.get("budget_buckets", {})}

    class _FinanceHubAPI(llm.API):
        async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
            return llm.APIInstance(
                api=self,
                api_prompt="Read-only tools to query Finance & Banking Hub net worth, accounts, holdings, cashflow, and budgets.",
                llm_context=llm_context,
                tools=[_NetWorthTool(), _CashflowTool(), _AccountsTool(), _HoldingsTool(), _BudgetsTool()],
            )

    lock = hass.data.setdefault(DATA_LLM_LOCK, asyncio.Lock())
    async with lock:
        refs = hass.data.get(DATA_LLM_REFS, 0)
        if refs == 0:
            hass.data[DATA_LLM_UNLOAD] = llm.async_register_api(
                hass, _FinanceHubAPI(hass=hass, id=DOMAIN, name="Finance & Banking Hub")
            )
        hass.data[DATA_LLM_REFS] = refs + 1

    @callback
    def _async_release() -> None:
        remaining = max(0, hass.data.get(DATA_LLM_REFS, 1) - 1)
        hass.data[DATA_LLM_REFS] = remaining
        if remaining == 0 and (unload := hass.data.pop(DATA_LLM_UNLOAD, None)) is not None:
            unload()

    return _async_release
