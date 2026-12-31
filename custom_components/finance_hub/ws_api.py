# mypy: disable-error-code="dict-item"
"""WebSocket API for the Finance & Banking Copilot embedded panel."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import callback

from .const import DOMAIN
from .history_store import parse_csv_transactions
from .hub_coordinator import HUB_COORDINATOR_KEY
from .providers.informer import async_resolve_informer
from .providers.yahoo import async_fetch_yahoo_quote_and_chart
from .ws_contracts_hygiene import async_register_contracts_hygiene_ws
from .ws_moneymanager import async_register_moneymanager_ws
from .ws_options import async_register_options_ws
from .ws_snapshot import _jwt_ttl, build_copilot_snapshot
from .ws_traderepublic import _get_tr_coord, async_register_tr_ws

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

DATA_WS_REGISTERED = f"{DOMAIN}_ws_registered"

__all__ = [
    "DATA_WS_REGISTERED",
    "_get_tr_coord",
    "_jwt_ttl",
    "async_setup_ws_api",
    "build_copilot_snapshot",
]


@callback
def async_setup_ws_api(hass: HomeAssistant) -> None:
    """Register Finance & Banking Copilot WebSocket commands once."""
    if DATA_WS_REGISTERED in hass.data:
        return
    try:
        from homeassistant.components import websocket_api
    except ImportError:
        return

    @websocket_api.websocket_command({"type": "finance_hub/copilot_snapshot"})
    @websocket_api.async_response
    async def ws_copilot_snapshot(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        snapshot = await hass.async_add_executor_job(build_copilot_snapshot, hass, hub)
        connection.send_result(msg["id"], snapshot)

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/sync_now",
            vol.Optional("full_sync", default=False): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_sync_now(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        if msg.get("full_sync"):
            for eid, coord in list(hass.data.get(DOMAIN, {}).items()):
                if str(eid).startswith("_") or coord is hub:
                    continue
                if hasattr(coord, "_force_full_sync"):
                    coord._force_full_sync = True
                if hasattr(coord, "async_refresh"):
                    await coord.async_refresh()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/upsert_manual_account",
            vol.Required("account_id"): str,
            vol.Required("name"): str,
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
            vol.Optional("currency", default="EUR"): str,
            vol.Optional("iban", default=""): str,
            vol.Optional("interest_rate"): vol.Any(vol.Coerce(float), str, None),
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_upsert_manual_account(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        hub.history_store.upsert_manual_account(
            account_id=msg["account_id"].strip(),
            name=msg["name"].strip(),
            balance=float(msg["balance"]),
            account_type=msg["account_type"],
            currency=msg["currency"],
            iban=msg["iban"],
            interest_rate=msg.get("interest_rate"),
        )
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/set_budget",
            vol.Required("category"): str,
            vol.Required("monthly_limit"): vol.Coerce(float),
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_budget(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        hub.history_store.set_budget(msg["category"], float(msg["monthly_limit"]))
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/set_category_rule",
            vol.Required("pattern"): str,
            vol.Required("category"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_category_rule(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        hub.history_store.set_category_rule(msg["pattern"], msg["category"])
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/set_asset_override",
            vol.Required("identifier"): str,
            vol.Required("asset_class"): vol.In(
                ["etf", "etc", "stock", "crypto", "other"]
            ),
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_asset_override(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        hub.history_store.set_asset_override(msg["identifier"], msg["asset_class"])
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/set_account_interest_rate",
            vol.Required("account_key"): str,
            vol.Required("interest_rate"): vol.Any(vol.Coerce(float), None),
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_account_interest_rate(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        hub.history_store.set_account_interest_rate(
            msg["account_key"],
            float(msg["interest_rate"]) if msg["interest_rate"] is not None else None,
        )
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/security_detail",
            vol.Required("query"): str,
            vol.Optional("isin", default=""): str,
            vol.Optional("range", default="1mo"): vol.In(
                ["1d", "5d", "1mo", "3mo", "1y"]
            ),
        }
    )
    @websocket_api.async_response
    async def ws_security_detail(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        session = async_get_clientsession(hass)
        q = str(msg["query"]).strip()
        isin = str(msg.get("isin") or "").strip().upper()
        rng = str(msg.get("range") or "1mo")
        inf_res, yah_res = await asyncio.gather(
            async_resolve_informer(session, isin or q),
            async_fetch_yahoo_quote_and_chart(session, isin or q, range_str=rng),
            return_exceptions=True,
        )
        connection.send_result(
            msg["id"],
            {
                "informer": inf_res if isinstance(inf_res, dict) else None,
                "yahoo": yah_res if isinstance(yah_res, dict) else None,
            },
        )

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/import_transactions",
            vol.Required("account_id"): str,
            vol.Optional("source_type", default="generic_csv"): vol.In(
                ["ing_csv", "revolut_csv", "generic_csv", "json"]
            ),
            vol.Required("csv_content"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_import_transactions(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        raw_content = str(msg["csv_content"])
        if len(raw_content.encode("utf-8")) > 5 * 1024 * 1024:
            connection.send_error(
                msg["id"], "payload_too_large", "Import content exceeds 5 MB limit"
            )
            return
        await hub.history_store.async_load()
        parsed = parse_csv_transactions(
            raw_content,
            source_type=msg["source_type"],
            account_id=msg["account_id"],
        )
        added = hub.history_store.upsert_transactions(
            msg["account_id"], parsed, source=msg["source_type"]
        )
        await hub.async_recompute()
        connection.send_result(
            msg["id"], {"ok": True, "parsed": len(parsed), "added": added}
        )

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/set_safe_to_spend_config",
            vol.Optional("salary_day"): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=31)
            ),
            vol.Optional("monthly_income_override"): vol.Any(vol.Coerce(float), None),
            vol.Optional("payday_cycle_enabled"): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_safe_to_spend_config(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        cfg = dict(hub.history_store.data.get("safe_to_spend_config") or {})
        if "salary_day" in msg:
            cfg["salary_day"] = int(msg["salary_day"])
        if "monthly_income_override" in msg:
            val = msg["monthly_income_override"]
            cfg["monthly_income_override"] = (
                float(val) if val is not None and float(val) > 0 else None
            )
        if "payday_cycle_enabled" in msg:
            cfg["payday_cycle_enabled"] = bool(msg["payday_cycle_enabled"])
        hub.history_store.data["safe_to_spend_config"] = cfg
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "safe_to_spend_config": cfg})

    @websocket_api.websocket_command({"type": "finance_hub/delete_manual_account", vol.Required("account_id"): str})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_delete_manual_account(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        removed = hub.history_store.delete_manual_account(msg["account_id"].strip())
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "removed": removed})

    @websocket_api.websocket_command({"type": "finance_hub/delete_category_rule", vol.Required("pattern"): str})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_delete_category_rule(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        removed = hub.history_store.delete_category_rule(msg["pattern"])
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "removed": removed})

    @websocket_api.websocket_command({"type": "finance_hub/delete_budget", vol.Required("category"): str})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_delete_budget(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        removed = hub.history_store.delete_budget(msg["category"])
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "removed": removed})

    @websocket_api.websocket_command({"type": "finance_hub/delete_asset_override", vol.Required("identifier"): str})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_delete_asset_override(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        removed = hub.history_store.delete_asset_override(msg["identifier"])
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "removed": removed})

    websocket_api.async_register_command(hass, ws_copilot_snapshot)
    websocket_api.async_register_command(hass, ws_sync_now)
    websocket_api.async_register_command(hass, ws_upsert_manual_account)
    websocket_api.async_register_command(hass, ws_delete_manual_account)
    websocket_api.async_register_command(hass, ws_set_budget)
    websocket_api.async_register_command(hass, ws_delete_budget)
    websocket_api.async_register_command(hass, ws_set_category_rule)
    websocket_api.async_register_command(hass, ws_delete_category_rule)
    websocket_api.async_register_command(hass, ws_set_asset_override)
    websocket_api.async_register_command(hass, ws_delete_asset_override)
    websocket_api.async_register_command(hass, ws_set_account_interest_rate)
    websocket_api.async_register_command(hass, ws_set_safe_to_spend_config)
    websocket_api.async_register_command(hass, ws_security_detail)
    websocket_api.async_register_command(hass, ws_import_transactions)
    async_register_tr_ws(hass, websocket_api)
    async_register_moneymanager_ws(hass, websocket_api)
    async_register_contracts_hygiene_ws(hass, websocket_api)
    async_register_options_ws(hass, websocket_api)
    hass.data[DATA_WS_REGISTERED] = True
