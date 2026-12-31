"""Extended service handlers for Paperless, AI insights, receipts, brokers, and budgets."""

from __future__ import annotations

from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN, SERVICE_GENERATE_AI_INSIGHTS, SERVICE_SYNC_PAPERLESS
from .hub_coordinator import HUB_COORDINATOR_KEY
from .providers.alpaca import AlpacaCoordinator
from .providers.trading212 import Trading212Coordinator
from .services_schemas import _resolve_provider_coord


def register_extended_services(hass: HomeAssistant) -> None:
    """Register broker, Paperless, AI insights, receipt, and hygiene services."""

    async def async_handle_t212_cancel(call: ServiceCall) -> None:
        coord = _resolve_provider_coord(
            hass, Trading212Coordinator, call.data.get("entry_id")
        )
        await coord.client.cancel_order(
            str(call.data["order_id"]),
            confirm_live=bool(call.data.get("confirm_live", False)),
        )
        await coord.async_request_refresh()

    async def async_handle_t212_cancel_all(call: ServiceCall) -> None:
        coord = _resolve_provider_coord(
            hass, Trading212Coordinator, call.data.get("entry_id")
        )
        await coord.client.cancel_all_orders(
            confirm_live=bool(call.data.get("confirm_live", False))
        )
        await coord.async_request_refresh()

    async def async_handle_alpaca_place(call: ServiceCall) -> None:
        coord = _resolve_provider_coord(
            hass, AlpacaCoordinator, call.data.get("entry_id")
        )
        payload: dict[str, Any] = {
            "symbol": str(call.data["symbol"]),
            "side": str(call.data["side"]),
            "type": str(call.data["order_type"]),
            "time_in_force": str(call.data["time_in_force"]),
        }
        for opt in ("qty", "notional", "limit_price", "stop_price"):
            if opt in call.data and call.data[opt] is not None:
                payload[opt] = str(call.data[opt])
        await coord.client.place_order(
            payload, confirm_live=bool(call.data.get("confirm_live", False))
        )
        await coord.async_request_refresh()

    async def async_handle_alpaca_cancel(call: ServiceCall) -> None:
        coord = _resolve_provider_coord(
            hass, AlpacaCoordinator, call.data.get("entry_id")
        )
        await coord.client.cancel_order(
            str(call.data["order_id"]),
            confirm_live=bool(call.data.get("confirm_live", False)),
        )
        await coord.async_request_refresh()

    async def async_handle_alpaca_close(call: ServiceCall) -> None:
        coord = _resolve_provider_coord(
            hass, AlpacaCoordinator, call.data.get("entry_id")
        )
        await coord.client.close_position(
            str(call.data["symbol"]),
            qty=call.data.get("qty"),
            percentage=call.data.get("percentage"),
            confirm_live=bool(call.data.get("confirm_live", False)),
        )
        await coord.async_request_refresh()

    hass.services.async_register(
        DOMAIN,
        "trading212_cancel_order",
        async_handle_t212_cancel,
        schema=vol.Schema(
            {
                vol.Required("order_id"): cv.string,
                vol.Optional("entry_id"): cv.string,
                vol.Optional("confirm_live", default=False): cv.boolean,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "trading212_cancel_all_orders",
        async_handle_t212_cancel_all,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Optional("confirm_live", default=False): cv.boolean,
            }
        ),
    )

    async def async_handle_sync_paperless(call: ServiceCall) -> dict[str, Any]:
        from .const import (
            CONF_AI_DOC_MATCHING,
            CONF_AI_ENABLED,
            CONF_AI_ENTITY_ID,
            CONF_PAPERLESS_PENDING_MAX_AGE_DAYS,
            DEFAULT_PAPERLESS_PENDING_MAX_AGE_DAYS,
        )
        from .paperless_sync import (
            async_fetch_lookup_maps,
            async_fetch_paperless_documents,
            async_reconcile_invoices_with_ai,
            extract_invoice_metadata,
            resolve_document_lookups,
        )

        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None or not hasattr(hub, "history_store"):
            raise HomeAssistantError("Finance Hub coordinator not ready")
        await hub.history_store.async_load()
        base_url = str(call.data["paperless_url"])
        token = str(call.data["api_token"])
        doc_id = call.data.get("document_id")
        dry_run = bool(call.data.get("dry_run", False))
        reset_links = bool(call.data.get("reset_links", False))
        entry_opts = (
            hub._get_hub_options()
            if hasattr(hub, "_get_hub_options")
            else (getattr(getattr(hub, "config_entry", None), "options", {}) or {})
        )
        pending_max_age = int(
            call.data.get(
                "pending_max_age_days",
                entry_opts.get(
                    CONF_PAPERLESS_PENDING_MAX_AGE_DAYS,
                    DEFAULT_PAPERLESS_PENDING_MAX_AGE_DAYS,
                ),
            )
        )

        reset_removed = 0
        if reset_links and not dry_run:
            strip_keys = (
                "paperless_doc_id",
                "paperless_url",
                "invoice_ref",
                "payment_method",
                "doc_kind",
                "gross_amount",
                "net_amount",
                "vat_amount",
                "vendor_iban",
                "vendor_tax_id",
                "beleg_ocr_status",
                "gross_salary",
                "net_salary",
                "total_taxes",
                "total_social",
                "tax_class",
                "payroll_month",
                "employer_name",
            )
            tx_map = hub.history_store.data.get("transactions", {})
            for k in list(tx_map.keys()):
                if tx_map[k].get("source") == "paperless_pending":
                    del tx_map[k]
                    reset_removed += 1
                elif tx_map[k].get("paperless_doc_id") is not None:
                    for sk in strip_keys:
                        tx_map[k].pop(sk, None)
                    reset_removed += 1

        docs = await async_fetch_paperless_documents(base_url, token, document_id=doc_id, hass=hass)
        maps = await async_fetch_lookup_maps(base_url, token, hass=hass)
        resolved = [resolve_document_lookups(d, maps) for d in docs]
        invoices = [m for d in resolved if (m := extract_invoice_metadata(d, base_url, custom_fields=maps.get("custom_fields"))) is not None]
        ai_doc_on = bool(entry_opts.get(CONF_AI_ENABLED, True)) and bool(entry_opts.get(CONF_AI_DOC_MATCHING, True))
        raw_ai = str(call.data.get("ai_entity_id") or entry_opts.get(CONF_AI_ENTITY_ID) or "").strip()
        ai_entity_id = (raw_ai or None) if (ai_doc_on or call.data.get("ai_entity_id")) else None
        invoices = [inv for inv in invoices if isinstance(inv, dict) and inv.get("paperless_doc_id") is not None]
        stats = await async_reconcile_invoices_with_ai(
            hass,
            ai_entity_id,
            invoices,
            hub.history_store,
            dry_run=dry_run,
            pending_max_age_days=pending_max_age,
        )
        if reset_links:
            stats["reset_removed"] = reset_removed
        if (stats.pop("needs_save", False) or reset_removed > 0) and not dry_run:
            await hub.history_store.async_save()
            if hasattr(hub, "async_recompute"):
                await hub.async_recompute()
            else:
                hub.async_update_listeners()
        return stats

    async def async_handle_generate_ai_insights(call: ServiceCall) -> dict[str, Any]:
        from .ai_insights import async_generate_ai_insights
        from .const import CONF_AI_ENTITY_ID, CONF_AI_NOTIFY_SERVICE

        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None or not hasattr(hub, "history_store"):
            raise HomeAssistantError("Finance Hub coordinator not ready")
        await hub.history_store.async_load()
        entry_opts = (
            hub._get_hub_options()
            if hasattr(hub, "_get_hub_options")
            else (getattr(getattr(hub, "config_entry", None), "options", {}) or {})
        )
        ai_entity = str(
            call.data.get("ai_entity_id") or entry_opts.get(CONF_AI_ENTITY_ID) or ""
        ).strip()
        kind = str(call.data.get("kind") or "all")
        year = call.data.get("year")
        notify_svc = (
            str(entry_opts.get(CONF_AI_NOTIFY_SERVICE) or "")
            if call.data.get("notify", False)
            else ""
        )
        insights = await async_generate_ai_insights(
            hass, hub, ai_entity, kind=kind, year=year, notify_service=notify_svc
        )
        if hasattr(hub, "async_recompute"):
            await hub.async_recompute()
        else:
            hub.async_update_listeners()
        return {
            "ok": True,
            "kind": kind,
            "ai_entity_id": ai_entity,
            "keys": list(insights.keys()),
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_SYNC_PAPERLESS,
        async_handle_sync_paperless,
        schema=vol.Schema(
            {
                vol.Required("paperless_url"): cv.string,
                vol.Required("api_token"): cv.string,
                vol.Optional("document_id"): vol.Coerce(int),
                vol.Optional("dry_run", default=False): cv.boolean,
                vol.Optional("reset_links", default=False): cv.boolean,
                vol.Optional("pending_max_age_days"): vol.Coerce(int),
                vol.Optional("ai_entity_id"): cv.string,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GENERATE_AI_INSIGHTS,
        async_handle_generate_ai_insights,
        schema=vol.Schema(
            {
                vol.Optional("kind", default="all"): vol.In(
                    ["all", "forecast", "yoy", "anomalies"]
                ),
                vol.Optional("year"): vol.Coerce(int),
                vol.Optional("ai_entity_id"): cv.string,
                vol.Optional("notify", default=False): cv.boolean,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "alpaca_place_order",
        async_handle_alpaca_place,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required("symbol"): cv.string,
                vol.Required("side"): vol.In(["buy", "sell"]),
                vol.Required("order_type"): vol.In(
                    ["market", "limit", "stop", "stop_limit"]
                ),
                vol.Required("time_in_force"): vol.In(["day", "gtc", "ioc", "fok"]),
                vol.Optional("qty"): vol.Coerce(float),
                vol.Optional("notional"): vol.Coerce(float),
                vol.Optional("limit_price"): vol.Coerce(float),
                vol.Optional("stop_price"): vol.Coerce(float),
                vol.Optional("confirm_live", default=False): cv.boolean,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "alpaca_cancel_order",
        async_handle_alpaca_cancel,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required("order_id"): cv.string,
                vol.Optional("confirm_live", default=False): cv.boolean,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "alpaca_close_position",
        async_handle_alpaca_close,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required("symbol"): cv.string,
                vol.Optional("qty"): vol.Coerce(float),
                vol.Optional("percentage"): vol.Coerce(float),
                vol.Optional("confirm_live", default=False): cv.boolean,
            }
        ),
    )

    from .receipt_sync import SERVICE_INGEST_RECEIPT, async_ingest_grocery_receipt

    async def async_handle_ingest_receipt(call: ServiceCall) -> dict[str, Any]:
        return await async_ingest_grocery_receipt(hass, dict(call.data))

    hass.services.async_register(
        DOMAIN,
        SERVICE_INGEST_RECEIPT,
        async_handle_ingest_receipt,
        schema=vol.Schema(
            {
                vol.Required("receipt_id"): cv.string,
                vol.Required("provider"): cv.string,
                vol.Optional("store_name"): cv.string,
                vol.Optional("market"): cv.string,
                vol.Required("date"): cv.string,
                vol.Required("total"): vol.Coerce(float),
                vol.Optional("currency", default="EUR"): cv.string,
                vol.Optional("payment_method", default="card"): cv.string,
                vol.Optional("items", default=[]): list,
                vol.Optional("discounts_total"): vol.Any(vol.Coerce(float), None),
                vol.Optional("receipt_url", default=""): cv.string,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def async_handle_set_exclusion(call: ServiceCall) -> dict[str, Any]:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None or not hasattr(hub, "history_store"):
            raise HomeAssistantError("Finance Hub coordinator not ready")
        await hub.history_store.async_load()
        item_type = str(call.data["item_type"])
        item_id = str(call.data["item_id"])
        action = str(call.data.get("action", "exclude"))
        reason = str(call.data.get("reason", ""))
        ex_list: list[dict[str, Any]] = list(
            hub.history_store.data.get("exclusions") or []
        )
        ex_list = [
            e
            for e in ex_list
            if not (e.get("item_type") == item_type and e.get("item_id") == item_id)
        ]
        if action in ("exclude", "approve"):
            status = "excluded" if action == "exclude" else "approved"
            ex_list.append(
                {
                    "item_type": item_type,
                    "item_id": item_id,
                    "reason": reason,
                    "status": status,
                    "payload": {},
                }
            )
        hub.history_store.data["exclusions"] = ex_list
        await hub.history_store.async_save()
        await hub.async_recompute()
        return {
            "ok": True,
            "item_type": item_type,
            "item_id": item_id,
            "action": action,
        }

    async def async_handle_review_quarantine(call: ServiceCall) -> dict[str, Any]:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None or not hasattr(hub, "history_store"):
            raise HomeAssistantError("Finance Hub coordinator not ready")
        await hub.history_store.async_load()
        item_id = str(call.data["item_id"])
        decision = str(call.data["decision"])
        q_map: dict[str, dict[str, Any]] = hub.history_store.data.setdefault(
            "quarantine_queue", {}
        )
        entry = q_map.get(item_id)
        if not isinstance(entry, dict):
            raise HomeAssistantError(f"Quarantine item not found: {item_id}")
        if decision == "restore_original" and entry.get("item_type") == "snapshot":
            date_key = item_id.split(":", 1)[-1]
            orig = entry.get("original")
            if isinstance(orig, dict):
                hub.history_store.data.setdefault("snapshots", {})[date_key] = dict(
                    orig
                )
            entry["status"] = "restored"
        else:
            entry["status"] = "approved"
        await hub.history_store.async_save()
        await hub.async_recompute()
        return {"ok": True, "item_id": item_id, "decision": decision}

    async def async_handle_recompute_auto_budgets(call: ServiceCall) -> dict[str, Any]:
        from .analytics import compute_auto_budgets

        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None or not hasattr(hub, "history_store"):
            raise HomeAssistantError("Finance Hub coordinator not ready")
        await hub.history_store.async_load()
        months = int(call.data.get("months", 6))
        data = hub.data or {}
        existing = hub.history_store.data.get("budgets", {})
        ex_list = list(hub.history_store.data.get("exclusions") or [])
        updated = compute_auto_budgets(
            list(data.get("transactions") or hub.history_store.get_all_transactions()),
            existing,
            own_ibans=set(data.get("own_ibans") or ()),
            own_names=set(data.get("own_names") or ()),
            custom_rules=hub.history_store.data.get("category_rules", []),
            excluded_tx_ids={
                str(e.get("item_id"))
                for e in ex_list
                if e.get("item_type") == "tx" and e.get("status") == "excluded"
            },
            excluded_accounts={
                str(e.get("item_id"))
                for e in ex_list
                if e.get("item_type") == "account" and e.get("status") == "excluded"
            },
            months=months,
        )
        hub.history_store.data["budgets"] = updated
        await hub.history_store.async_save()
        await hub.async_recompute()
        return {"ok": True, "budgets": updated}

    hass.services.async_register(
        DOMAIN,
        "set_exclusion",
        async_handle_set_exclusion,
        schema=vol.Schema(
            {
                vol.Required("item_type"): vol.In(["tx", "account", "snapshot"]),
                vol.Required("item_id"): cv.string,
                vol.Optional("action", default="exclude"): vol.In(
                    ["exclude", "approve", "revert"]
                ),
                vol.Optional("reason", default=""): cv.string,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "review_quarantine",
        async_handle_review_quarantine,
        schema=vol.Schema(
            {
                vol.Required("item_id"): cv.string,
                vol.Required("decision"): vol.In(["keep_repaired", "restore_original"]),
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "recompute_auto_budgets",
        async_handle_recompute_auto_budgets,
        schema=vol.Schema(
            {
                vol.Optional("months", default=6): vol.All(
                    vol.Coerce(int), vol.Range(min=3, max=12)
                ),
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )

    from .services_market_trade import register_market_and_trade_services

    register_market_and_trade_services(hass)
