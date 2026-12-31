"""Banking, transactions, cashflow, recurring, AI insights, and sync MCP tools for Finance Hub."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import DOMAIN, SERVICE_SYNC, SERVICE_UPSERT_MANUAL_ACCOUNT
from .hub_coordinator import HUB_COORDINATOR_KEY

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _hub(hass: HomeAssistant) -> Any:
    return hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)


def register_banking_tools(core: Any, hass: HomeAssistant) -> None:
    """Register banking, cashflow, recurring, insights, and sync tools."""

    @core.tool(
        "finance_get_transactions",
        "Query recent bank/card transactions with optional search text, category, IBAN, and date filters.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "category": {"type": "string"},
                "iban": {"type": "string"},
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
        },
        read_only=True,
        category="banking",
    )
    async def _transactions(args: dict[str, Any]) -> dict[str, Any]:
        hub = _hub(hass)
        if hub is None:
            return {"error": "hub_not_ready"}
        txs = list((hub.data or {}).get("transactions") or [])
        q = str(args.get("query") or "").strip().lower()
        cat = str(args.get("category") or "").strip().lower()
        iban = str(args.get("iban") or "").strip().lower()
        s_date = str(args.get("start_date") or "").strip()
        e_date = str(args.get("end_date") or "").strip()
        filtered: list[dict[str, Any]] = []
        for tx in txs:
            if not isinstance(tx, dict):
                continue
            ds = str(tx.get("date") or "")[:10]
            if s_date and ds < s_date:
                continue
            if e_date and ds > e_date:
                continue
            if (
                iban
                and iban
                not in str(tx.get("iban") or tx.get("account_id") or "").lower()
            ):
                continue
            if cat and cat != str(tx.get("category") or "").lower():
                continue
            if q:
                blob = f"{tx.get('purpose', '')} {tx.get('applicant_name', '')} {tx.get('merchant', '')}".lower()
                if q not in blob:
                    continue
            filtered.append(tx)
        limit = max(1, min(int(args.get("limit") or 50), 250))
        return {"total_matching": len(filtered), "transactions": filtered[:limit]}

    @core.tool(
        "finance_get_cashflow_summary",
        "Get monthly income, expenses, savings rate, and category breakdown.",
        read_only=True,
        category="analytics",
    )
    async def _cashflow(_args: dict[str, Any]) -> dict[str, Any]:
        hub = _hub(hass)
        if hub is None or not getattr(hub, "data", None):
            return {"error": "hub_not_ready"}
        a = hub.data.get("analytics") or {}
        return {
            "monthly_income": a.get("monthly_income", 0),
            "monthly_expenses": a.get("monthly_expenses", 0),
            "monthly_savings_rate": a.get("monthly_savings_rate", 0),
            "by_category": a.get("by_category") or {},
            "budget_buckets": a.get("budget_buckets") or {},
        }

    @core.tool(
        "finance_get_recurring_payments",
        "List detected recurring payments, subscriptions, and expected monthly fixed costs.",
        read_only=True,
        category="analytics",
    )
    async def _recurring(_args: dict[str, Any]) -> dict[str, Any]:
        hub = _hub(hass)
        if hub is None or not getattr(hub, "data", None):
            return {"error": "hub_not_ready"}
        a = hub.data.get("analytics") or {}
        subs = list(a.get("subscriptions") or [])
        rules = list(a.get("recurring_rules") or [])
        return {
            "subscriptions": subs,
            "recurring_rules": rules,
            "recurring": [*subs, *rules],
        }

    @core.tool(
        "finance_get_ai_insights",
        "Retrieve latest AI financial insights, forecasts, and anomaly notes.",
        read_only=True,
        category="analytics",
    )
    async def _insights(_args: dict[str, Any]) -> dict[str, Any]:
        hub = _hub(hass)
        if hub is None or not getattr(hub, "data", None):
            return {"error": "hub_not_ready"}
        store = getattr(hub, "history_store", None)
        stored_insights = (
            (store.data or {}).get("ai_insights") if store is not None and isinstance(getattr(store, "data", None), dict) else None
        )
        return {"ai_insights": stored_insights or hub.data.get("ai_insights") or {}}

    @core.tool(
        "finance_trigger_sync",
        "Trigger immediate synchronization of banks/brokers and recompute the Finance Hub.",
        {"type": "object", "properties": {"entry_id": {"type": "string"}}},
        read_only=False,
        category="sync",
    )
    async def _sync(args: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if args.get("entry_id"):
            payload["entry_id"] = str(args["entry_id"])
        await hass.services.async_call(DOMAIN, SERVICE_SYNC, payload, blocking=True)
        hub = _hub(hass)
        if hub is not None and hasattr(hub, "async_recompute"):
            await hub.async_recompute()
        return {"ok": True}

    @core.tool(
        "finance_upsert_manual_account",
        "Create or update a manual external account (cash, Revolut, loan, etc.).",
        {
            "type": "object",
            "properties": {
                "account_id": {"type": "string"},
                "name": {"type": "string"},
                "balance": {"type": "number"},
                "account_type": {"type": "string", "default": "girokonto"},
                "currency": {"type": "string", "default": "EUR"},
                "iban": {"type": "string"},
                "interest_rate": {"type": "number"},
            },
            "required": ["account_id", "name", "balance"],
        },
        read_only=False,
        category="banking",
    )
    async def _upsert_account(args: dict[str, Any]) -> dict[str, Any]:
        allowed_keys = (
            "account_id",
            "name",
            "balance",
            "account_type",
            "currency",
            "iban",
            "interest_rate",
        )
        payload = {k: args[k] for k in allowed_keys if k in args}
        await hass.services.async_call(
            DOMAIN, SERVICE_UPSERT_MANUAL_ACCOUNT, payload, blocking=True
        )
        return {"ok": True, "account_id": payload.get("account_id")}

    @core.tool(
        "finance_get_mail_documents",
        "List recent invoices and orders discovered via Mail Hub (empty if mail_hub is unavailable).",
        read_only=True,
        category="banking",
    )
    async def _mail_documents(_args: dict[str, Any]) -> dict[str, Any]:
        hub = hass.data.get(DOMAIN, {}).get("_hub_coordinator")
        docs = (
            list((hub.data or {}).get("mail_hub_documents") or [])
            if hub is not None
            else []
        )
        return {"count": len(docs), "documents": docs}
