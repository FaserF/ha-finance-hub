"""Runtime-guarded read-only LLM API for FinTS Copilot (HA 2026.10+)."""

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


async def async_setup_llm_api(hass: HomeAssistant) -> CALLBACK_TYPE | None:
    """Register ref-counted read-only FinTS Copilot LLM API when HA supports ToolResult."""
    if not _is_supported():
        return None
    from homeassistant.helpers import llm

    class _NetWorthTool(llm.Tool):
        name = "fints_get_net_worth"
        description = "Get total net worth, depot, cash, ETF, stock, and crypto totals."
        parameters: Any = vol.Schema({})

        async def async_call(
            self,
            hass: HomeAssistant,
            tool_input: llm.ToolInput,
            llm_context: llm.LLMContext,
        ) -> Any:
            hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
            if hub is None or not hub.data:
                return {"error": "not_ready"}
            p = hub.data.get("portfolio", {})
            return {
                "total_net_worth": p.get("total_net_worth", 0),
                "total_depot": p.get("total_depot", 0),
                "total_cash": p.get("total_cash", 0),
                "etfs_total": p.get("etfs_total", 0),
                "stocks_total": p.get("stocks_total", 0),
                "crypto_total": p.get("crypto_total", 0),
            }

    class _CashflowTool(llm.Tool):
        name = "fints_get_cashflow_summary"
        description = "Get monthly income, expenses, and savings rate summary."
        parameters: Any = vol.Schema({})

        async def async_call(
            self,
            hass: HomeAssistant,
            tool_input: llm.ToolInput,
            llm_context: llm.LLMContext,
        ) -> Any:
            hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
            if hub is None or not hub.data:
                return {"error": "not_ready"}
            a = hub.data.get("analytics", {})
            return {
                "monthly_income": a.get("monthly_income", 0),
                "monthly_expenses": a.get("monthly_expenses", 0),
                "savings_rate_pct": a.get("savings_rate_pct", 0),
            }

    class _FinTSAPI(llm.API):
        async def async_get_api_instance(
            self, llm_context: llm.LLMContext
        ) -> llm.APIInstance:
            return llm.APIInstance(
                api=self,
                api_prompt="Read-only tools to query FinTS Copilot net worth and cashflow.",
                llm_context=llm_context,
                tools=[_NetWorthTool(), _CashflowTool()],
            )

    lock = hass.data.setdefault(DATA_LLM_LOCK, asyncio.Lock())
    async with lock:
        refs = hass.data.get(DATA_LLM_REFS, 0)
        if refs == 0:
            hass.data[DATA_LLM_UNLOAD] = llm.async_register_api(
                hass, _FinTSAPI(hass=hass, id=DOMAIN, name="FinTS Copilot")
            )
        hass.data[DATA_LLM_REFS] = refs + 1

    @callback
    def _async_release() -> None:
        remaining = max(0, hass.data.get(DATA_LLM_REFS, 1) - 1)
        hass.data[DATA_LLM_REFS] = remaining
        if (
            remaining == 0
            and (unload := hass.data.pop(DATA_LLM_UNLOAD, None)) is not None
        ):
            unload()

    return _async_release
