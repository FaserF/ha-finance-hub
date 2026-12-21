"""Custom services for the FinTS Banking integration."""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from .const import (
    DOMAIN,
    SERVICE_GET_HOLDINGS,
    SERVICE_GET_STATEMENTS,
    SERVICE_GET_STATUS_PROTOCOL,
    SERVICE_GET_TRANSACTIONS,
    SERVICE_IMPORT_TRANSACTIONS,
    SERVICE_SET_ASSET_OVERRIDE,
    SERVICE_SET_BUDGET,
    SERVICE_SET_CATEGORY_RULE,
    SERVICE_SYNC,
    SERVICE_SYNC_PAPERLESS,
    SERVICE_UPSERT_MANUAL_ACCOUNT,
)
from .coordinator import FinTSDataUpdateCoordinator
from .helpers import mask_iban
from .history_store import parse_csv_transactions
from .hub_coordinator import HUB_COORDINATOR_KEY, FinTSPortfolioHubCoordinator
from .providers.alpaca import AlpacaCoordinator
from .providers.trading212 import Trading212Coordinator

_LOGGER = logging.getLogger(__name__)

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
            ["ing_csv", "revolut_csv", "generic_csv", "json"]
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
        vol.Required("asset_class"): vol.In(["etf", "stock", "crypto", "other"]),
        vol.Optional("entry_id"): cv.string,
    }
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


async def async_setup_services(hass: HomeAssistant) -> None:
    """Register FinTS integration services."""
    if hass.services.has_service(DOMAIN, SERVICE_SYNC):
        return

    async def async_handle_sync(call: ServiceCall) -> None:
        """Handle fints.sync service call."""
        entry_id = call.data.get("entry_id")
        coordinators: dict[str, Any] = {
            k: v
            for k, v in hass.data.get(DOMAIN, {}).items()
            if not k.startswith("_") and hasattr(v, "client")
        }

        if entry_id:
            if entry_id not in coordinators:
                raise HomeAssistantError(f"Config entry '{entry_id}' not found.")
            await coordinators[entry_id].async_request_refresh()
        else:
            for coord in coordinators.values():
                await coord.async_request_refresh()

    async def async_handle_get_transactions(call: ServiceCall) -> dict[str, Any]:
        """Handle fints.get_transactions service call."""
        iban = str(call.data["iban"]).replace(" ", "").upper()
        entry_id = call.data.get("entry_id")
        start_date: date | None = call.data.get("start_date")
        end_date: date | None = call.data.get("end_date")
        limit: int = call.data.get("limit", 50)

        coordinators: dict[str, FinTSDataUpdateCoordinator] = hass.data.get(DOMAIN, {})

        target_coordinator: FinTSDataUpdateCoordinator | None = None
        if entry_id:
            target_coordinator = coordinators.get(entry_id)
            if not target_coordinator:
                raise HomeAssistantError(f"Config entry '{entry_id}' not found.")
        else:
            # Locate coordinator containing this IBAN
            for coord in coordinators.values():
                if coord.data and iban in coord.data.get("accounts", {}):
                    target_coordinator = coord
                    break

        if not target_coordinator:
            raise HomeAssistantError(
                f"No FinTS account matching '{mask_iban(iban)}' found in active configurations."
            )

        if hasattr(target_coordinator.client, "session_id"):
            acc_meta = (target_coordinator.data or {}).get("accounts", {}).get(iban, {})
            uid = str(acc_meta.get("account_number") or iban)
            from datetime import timedelta

            d_to = end_date or date.today()
            d_from = start_date or (d_to - timedelta(days=30))
            transactions = await target_coordinator.client.async_get_transactions(
                uid,
                d_from,
                d_to,
                call.data.get("status"),
            )
        else:
            transactions = await target_coordinator.client.async_get_transactions(
                iban=iban,
                start_date=start_date,
                end_date=end_date,
            )

        return {
            "iban": iban,
            "count": len(transactions[:limit]),
            "transactions": transactions[:limit],
        }

    async def async_handle_get_holdings(call: ServiceCall) -> dict[str, Any]:
        """Handle fints.get_holdings service call."""
        account = str(call.data["account"]).replace(" ", "").upper()
        entry_id = call.data.get("entry_id")

        coordinators: dict[str, FinTSDataUpdateCoordinator] = hass.data.get(DOMAIN, {})

        target_coordinator: FinTSDataUpdateCoordinator | None = None
        if entry_id:
            target_coordinator = coordinators.get(entry_id)
            if not target_coordinator:
                raise HomeAssistantError(f"Config entry '{entry_id}' not found.")
        else:
            for coord in coordinators.values():
                if coord.data:
                    if account in coord.data.get(
                        "holdings_accounts", {}
                    ) or account in coord.data.get("accounts", {}):
                        target_coordinator = coord
                        break

        if not target_coordinator:
            raise HomeAssistantError(
                f"No FinTS depot account matching '{mask_iban(account)}' found in active configurations."
            )

        holdings = await target_coordinator.client.async_get_holdings(account)

        return {
            "account": account,
            "count": len(holdings),
            "holdings": holdings,
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_SYNC,
        async_handle_sync,
        schema=SYNC_SCHEMA,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_TRANSACTIONS,
        async_handle_get_transactions,
        schema=GET_TRANSACTIONS_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def async_handle_import_transactions(call: ServiceCall) -> dict[str, Any]:
        """Handle fints.import_transactions service call."""
        hub = _resolve_hub_coordinator(hass)
        await hub.history_store.async_load()
        content = call.data.get("csv_content")
        file_path = call.data.get("file_path")
        if not content and file_path:
            max_import_bytes = 10 * 1024 * 1024  # 10 MB

            def _read_allowed_file(raw_path: str) -> str:
                resolved = Path(raw_path).resolve()
                is_allowed = getattr(hass.config, "is_allowed_path", None)
                if callable(is_allowed) and not is_allowed(str(resolved)):
                    raise HomeAssistantError(
                        "Import file path is not in Home Assistant's allowlist_external_dirs."
                    )
                if not resolved.is_file():
                    raise HomeAssistantError("Import file not found.")
                if resolved.stat().st_size > max_import_bytes:
                    raise HomeAssistantError(
                        "Import file exceeds maximum allowed size (10 MB)."
                    )
                return resolved.read_text(encoding="utf-8")

            content = await hass.async_add_executor_job(
                _read_allowed_file, str(file_path)
            )
        if not content:
            raise HomeAssistantError("Provide either 'csv_content' or 'file_path'.")

        parsed = parse_csv_transactions(
            content,
            source_type=call.data["source_type"],
            account_id=call.data["account_id"],
        )
        added = hub.history_store.upsert_transactions(
            call.data["account_id"], parsed, source=call.data["source_type"]
        )
        await hub.async_recompute()
        return {"parsed": len(parsed), "added": added}

    async def async_handle_upsert_manual_account(call: ServiceCall) -> None:
        """Handle fints.upsert_manual_account service call."""
        hub = _resolve_hub_coordinator(hass)
        await hub.history_store.async_load()
        hub.history_store.upsert_manual_account(
            account_id=call.data["account_id"],
            name=call.data["name"],
            balance=call.data["balance"],
            account_type=call.data["account_type"],
            currency=call.data["currency"],
            iban=call.data["iban"],
            interest_rate=call.data.get("interest_rate"),
        )
        await hub.async_recompute()

    async def async_handle_set_category_rule(call: ServiceCall) -> None:
        """Handle fints.set_category_rule service call."""
        hub = _resolve_hub_coordinator(hass)
        await hub.history_store.async_load()
        hub.history_store.set_category_rule(call.data["pattern"], call.data["category"])
        await hub.async_recompute()

    async def async_handle_set_budget(call: ServiceCall) -> None:
        """Handle fints.set_budget service call."""
        hub = _resolve_hub_coordinator(hass)
        await hub.history_store.async_load()
        hub.history_store.set_budget(call.data["category"], call.data["monthly_limit"])
        await hub.async_recompute()

    async def async_handle_set_asset_override(call: ServiceCall) -> None:
        """Handle fints.set_asset_override service call."""
        hub = _resolve_hub_coordinator(hass)
        await hub.history_store.async_load()
        hub.history_store.set_asset_override(
            call.data["identifier"], call.data["asset_class"]
        )
        await hub.async_recompute()

    async def async_handle_get_statements(call: ServiceCall) -> dict[str, Any]:
        """Return cached/fetched bank statement metadata."""
        coord = _resolve_coordinator(hass, call.data.get("entry_id"))
        data = coord.data or {}
        return {
            "statements_count": data.get("statements_count", 0),
            "latest_statement_date": data.get("latest_statement_date"),
            "statements": data.get("statements", []),
        }

    async def async_handle_get_status_protocol(call: ServiceCall) -> dict[str, Any]:
        """Return FinTS execution status protocol entries."""
        coord = _resolve_coordinator(hass, call.data.get("entry_id"))
        data = coord.data or {}
        return {"status_protocol": data.get("status_protocol", [])}

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_HOLDINGS,
        async_handle_get_holdings,
        schema=GET_HOLDINGS_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_STATEMENTS,
        async_handle_get_statements,
        schema=SYNC_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_STATUS_PROTOCOL,
        async_handle_get_status_protocol,
        schema=SYNC_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_IMPORT_TRANSACTIONS,
        async_handle_import_transactions,
        schema=IMPORT_TRANSACTIONS_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_UPSERT_MANUAL_ACCOUNT,
        async_handle_upsert_manual_account,
        schema=UPSERT_MANUAL_ACCOUNT_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_CATEGORY_RULE,
        async_handle_set_category_rule,
        schema=SET_CATEGORY_RULE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_BUDGET,
        async_handle_set_budget,
        schema=SET_BUDGET_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_ASSET_OVERRIDE,
        async_handle_set_asset_override,
        schema=SET_ASSET_OVERRIDE_SCHEMA,
    )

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
            CONF_AI_ENTITY_ID,
            CONF_PAPERLESS_PENDING_MAX_AGE_DAYS,
            DEFAULT_PAPERLESS_PENDING_MAX_AGE_DAYS,
            SERVICE_GENERATE_AI_INSIGHTS,
        )
        from .paperless_sync import (
            async_fetch_lookup_maps,
            async_fetch_paperless_documents,
            extract_invoice_metadata,
            reconcile_invoices_with_history,
            resolve_document_lookups,
        )

        _ = SERVICE_GENERATE_AI_INSIGHTS
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None or not hasattr(hub, "history_store"):
            raise HomeAssistantError("Finance Hub coordinator not ready")
        base_url = str(call.data["paperless_url"])
        token = str(call.data["api_token"])
        doc_id = call.data.get("document_id")
        dry_run = bool(call.data.get("dry_run", False))
        reset_links = bool(call.data.get("reset_links", False))
        entry_opts = getattr(getattr(hub, "config_entry", None), "options", {}) or {}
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

        docs = await async_fetch_paperless_documents(
            base_url, token, document_id=doc_id
        )
        maps = await async_fetch_lookup_maps(base_url, token)
        resolved = [resolve_document_lookups(d, maps) for d in docs]
        invoices = [
            m
            for d in resolved
            if (
                m := extract_invoice_metadata(
                    d, base_url, custom_fields=maps.get("custom_fields")
                )
            )
            is not None
        ]
        stats = reconcile_invoices_with_history(
            invoices,
            hub.history_store,
            dry_run=dry_run,
            pending_max_age_days=pending_max_age,
        )
        if reset_links:
            stats["reset_removed"] = reset_removed
        _ = CONF_AI_ENTITY_ID
        if (stats.pop("needs_save", False) or reset_removed > 0) and not dry_run:
            await hub.history_store.async_save()
            hub.async_update_listeners()
        return stats

    async def async_handle_generate_ai_insights(call: ServiceCall) -> dict[str, Any]:
        from .ai_insights import async_generate_ai_insights
        from .const import CONF_AI_ENTITY_ID, CONF_AI_NOTIFY_SERVICE

        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None or not hasattr(hub, "history_store"):
            raise HomeAssistantError("Finance Hub coordinator not ready")
        entry_opts = getattr(getattr(hub, "config_entry", None), "options", {}) or {}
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
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "generate_ai_insights",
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
        if action == "exclude":
            ex_list.append(
                {
                    "item_type": item_type,
                    "item_id": item_id,
                    "reason": reason,
                    "status": "excluded",
                    "payload": {},
                }
            )
        elif action == "approve":
            ex_list.append(
                {
                    "item_type": item_type,
                    "item_id": item_id,
                    "reason": reason,
                    "status": "approved",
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


BROKER_SERVICES = (
    "trading212_cancel_order",
    "trading212_cancel_all_orders",
    "alpaca_place_order",
    "alpaca_cancel_order",
    "alpaca_close_position",
)


async def async_unload_services(hass: HomeAssistant) -> None:
    """Unload FinTS services if no entries remain."""
    if not hass.data.get(DOMAIN):
        for svc in (
            SERVICE_SYNC,
            SERVICE_GET_TRANSACTIONS,
            SERVICE_GET_HOLDINGS,
            SERVICE_GET_STATEMENTS,
            SERVICE_GET_STATUS_PROTOCOL,
            SERVICE_IMPORT_TRANSACTIONS,
            SERVICE_UPSERT_MANUAL_ACCOUNT,
            SERVICE_SET_CATEGORY_RULE,
            SERVICE_SET_BUDGET,
            SERVICE_SET_ASSET_OVERRIDE,
            SERVICE_SYNC_PAPERLESS,
            "ingest_receipt",
            "set_exclusion",
            "review_quarantine",
            "recompute_auto_budgets",
            *BROKER_SERVICES,
        ):
            hass.services.async_remove(DOMAIN, svc)
