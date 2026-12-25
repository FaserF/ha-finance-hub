"""WebSocket commands for native MoneyManager parity, dry-run import/export, and recurring rules."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_CONNECTION_TYPE, DOMAIN
from .hub_coordinator import HUB_COORDINATOR_KEY
from .moneymanager_sync import (
    async_fetch_all_moneymanager_history,
    export_moneymanager_tsv,
    import_moneymanager_to_history_store,
    materialize_recurring_transactions,
)
from .providers import CONNECTION_TYPE_MONEYMANAGER
from .providers.informer import async_resolve_informer

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _get_mm_coord_and_entry(hass: HomeAssistant) -> tuple[Any, Any]:
    domain_data = hass.data.get(DOMAIN, {})
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_MONEYMANAGER:
            return domain_data.get(entry.entry_id), entry
    return None, None


@callback
def async_register_moneymanager_ws(hass: HomeAssistant, websocket_api: Any) -> None:
    """Register MoneyManager native Mini App & bidirectional migration WS commands."""

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/add_manual_transaction",
            vol.Required("tx_type"): vol.In(["expense", "income", "transfer"]),
            vol.Required("amount"): vol.Coerce(float),
            vol.Required("date"): str,
            vol.Optional("category", default="Other"): str,
            vol.Optional("account", default="Bargeld"): str,
            vol.Optional("payment_method", default=""): str,
            vol.Optional("note", default=""): str,
            vol.Optional("detail", default=""): str,
            vol.Optional("purpose", default=""): str,
            vol.Optional("id", default=""): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_add_manual_tx(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        raw_amt = abs(float(msg["amount"]))
        signed_amt = raw_amt if msg["tx_type"] == "income" else -raw_amt
        tx_id = str(msg.get("id") or "").strip() or (
            f"man_{msg['date'][:10]}_{int(raw_amt * 100)}_{len(hub.history_store.get_all_transactions())}"
        )
        account = str(msg.get("account") or "Bargeld").strip() or "Bargeld"
        payment_method = str(msg.get("payment_method") or account).strip() or account
        note = str(msg.get("note") or "").strip()
        detail = str(msg.get("detail") or "").strip()
        purpose = str(
            msg.get("purpose")
            or (f"{note} ({detail})".strip(" ()") if detail else note)
        )
        tx = {
            "id": tx_id,
            "date": str(msg["date"])[:10],
            "amount": round(signed_amt, 2),
            "applicant_name": note or str(msg.get("category") or "Manual"),
            "purpose": purpose,
            "account_id": f"manual:{account}",
            "payment_method": payment_method,
            "note": note,
            "detail": detail,
            "source": "manual",
            "mm_category": str(msg.get("category") or "Other"),
            "is_internal": msg["tx_type"] == "transfer",
        }
        hub.history_store.upsert_transactions(tx["account_id"], [tx], source="manual")
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "id": tx_id})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/delete_manual_transaction",
            vol.Required("id"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_delete_manual_tx(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        txs = hub.history_store.data.get("transactions")
        if isinstance(txs, dict):
            txs.pop(str(msg["id"]), None)
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/set_recurring_rule",
            vol.Required("id"): str,
            vol.Required("name"): str,
            vol.Required("tx_type"): vol.In(["expense", "income", "transfer"]),
            vol.Required("amount"): vol.Coerce(float),
            vol.Required("cadence"): vol.In(
                ["daily", "weekly", "monthly", "quarterly", "yearly"]
            ),
            vol.Required("start_date"): str,
            vol.Optional("category", default="Subscriptions"): str,
            vol.Optional("account", default="Girokonto"): str,
            vol.Optional("dry_run", default=False): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_recurring_rule(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        rules = [
            r
            for r in (hub.history_store.data.get("recurring_rules") or [])
            if r.get("id") != msg["id"]
        ]
        rules.append(
            {
                "id": str(msg["id"]),
                "name": str(msg["name"]),
                "tx_type": str(msg["tx_type"]),
                "amount": round(abs(float(msg["amount"])), 2),
                "cadence": str(msg["cadence"]),
                "start_date": str(msg["start_date"])[:10],
                "category": str(msg.get("category") or "Subscriptions"),
                "account": str(msg.get("account") or "Girokonto"),
                "active": True,
            }
        )
        if msg.get("dry_run"):
            # Preview materialization without saving
            orig = hub.history_store.data.get("recurring_rules")
            hub.history_store.data["recurring_rules"] = rules
            preview = materialize_recurring_transactions(
                hub.history_store, dry_run=True
            )
            hub.history_store.data["recurring_rules"] = orig
            connection.send_result(
                msg["id"], {"ok": True, "dry_run": True, "would_generate": len(preview)}
            )
            return
        hub.history_store.data["recurring_rules"] = rules
        materialize_recurring_transactions(hub.history_store, dry_run=False)
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "dry_run": False})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/import_from_moneymanager",
            vol.Optional("dry_run", default=False): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_import_from_mm(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        mm_coord, mm_entry = _get_mm_coord_and_entry(hass)
        if mm_coord is None:
            connection.send_error(
                msg["id"], "not_found", "No MoneyManager connection configured"
            )
            return
        await hub.history_store.async_load()
        mm_txs = await async_fetch_all_moneymanager_history(
            mm_coord.client, cached_data=mm_coord.data
        )
        dry_run = bool(msg.get("dry_run", False))
        summary = import_moneymanager_to_history_store(
            hub.history_store, mm_txs, dry_run=dry_run
        )
        if not dry_run:
            await hub.async_recompute()
        summary["has_mm_entry"] = mm_entry is not None
        connection.send_result(msg["id"], summary)

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/remove_moneymanager_entry",
            vol.Optional("dry_run", default=False): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_remove_mm_entry(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        _, mm_entry = _get_mm_coord_and_entry(hass)
        if mm_entry is None:
            connection.send_result(msg["id"], {"ok": True, "removed": False})
            return
        if msg.get("dry_run"):
            connection.send_result(
                msg["id"],
                {
                    "ok": True,
                    "dry_run": True,
                    "would_remove_entry_id": mm_entry.entry_id,
                },
            )
            return
        await hass.config_entries.async_remove(mm_entry.entry_id)
        connection.send_result(
            msg["id"], {"ok": True, "removed": True, "entry_id": mm_entry.entry_id}
        )

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/export_to_moneymanager",
            vol.Optional("mode", default="tsv"): vol.In(["tsv", "push"]),
            vol.Optional("dry_run", default=False): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_export_to_mm(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        txs = (hub.data or {}).get(
            "transactions"
        ) or hub.history_store.get_all_transactions()
        mode = str(msg.get("mode") or "tsv")
        dry_run = bool(msg.get("dry_run", False))
        if mode == "tsv":
            tsv_data = export_moneymanager_tsv(txs)
            connection.send_result(
                msg["id"],
                {
                    "ok": True,
                    "mode": "tsv",
                    "dry_run": dry_run,
                    "count": len(txs),
                    "tsv": "" if dry_run else tsv_data,
                },
            )
            return
        mm_coord, _ = _get_mm_coord_and_entry(hass)
        if mm_coord is None:
            connection.send_error(
                msg["id"], "not_found", "No MoneyManager server configured for push"
            )
            return
        manual_txs = [t for t in txs if str(t.get("source") or "").startswith("manual")]
        if dry_run:
            connection.send_result(
                msg["id"],
                {
                    "ok": True,
                    "mode": "push",
                    "dry_run": True,
                    "would_push": len(manual_txs),
                },
            )
            return
        pushed = 0
        for t in manual_txs:
            amt = float(t.get("amount") or 0.0)
            ok = await mm_coord.client.create_entry(
                date=str(t.get("date") or "")[:10],
                amount=abs(amt),
                category=str(t.get("mm_category") or t.get("category") or "Other"),
                account=str(t.get("account_id") or "Cash").replace("manual:", ""),
                entry_type="Transfer"
                if t.get("is_internal")
                else ("Income" if amt >= 0 else "Expense"),
                note=str(t.get("applicant_name") or ""),
                detail=str(t.get("purpose") or ""),
            )
            if ok:
                pushed += 1
        connection.send_result(
            msg["id"], {"ok": True, "mode": "push", "dry_run": False, "pushed": pushed}
        )

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/delete_recurring_rule",
            vol.Required("id"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_delete_recurring_rule(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        hub.history_store.data["recurring_rules"] = [
            r
            for r in (hub.history_store.data.get("recurring_rules") or [])
            if r.get("id") != msg["id"]
        ]
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/set_position_tag",
            vol.Required("identifier"): str,
            vol.Required("tag"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_position_tag(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        tags = dict(hub.history_store.data.get("position_tags") or {})
        clean_tag = str(msg["tag"]).strip()
        if clean_tag:
            tags[str(msg["identifier"])] = clean_tag
        else:
            tags.pop(str(msg["identifier"]), None)
        hub.history_store.data["position_tags"] = tags
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/set_goal",
            vol.Required("id"): str,
            vol.Required("name"): str,
            vol.Required("target_amount"): vol.Coerce(float),
            vol.Optional("target_date", default=""): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_goal(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        goals = [
            g
            for g in (hub.history_store.data.get("financial_goals") or [])
            if g.get("id") != msg["id"]
        ]
        goals.append(
            {
                "id": str(msg["id"]),
                "name": str(msg["name"]),
                "target_amount": round(float(msg["target_amount"]), 2),
                "target_date": str(msg.get("target_date") or ""),
            }
        )
        hub.history_store.data["financial_goals"] = goals
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {"type": "finance_hub/delete_goal", vol.Required("id"): str}
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_delete_goal(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        hub.history_store.data["financial_goals"] = [
            g
            for g in (hub.history_store.data.get("financial_goals") or [])
            if g.get("id") != msg["id"]
        ]
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/informer_lookup",
            vol.Required("query"): str,
        }
    )
    @websocket_api.async_response
    async def ws_informer_lookup(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        res = await async_resolve_informer(
            async_get_clientsession(hass), str(msg["query"])
        )
        connection.send_result(msg["id"], res)

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/mark_tx_reviewed",
            vol.Optional("tx_ids"): [str],
            vol.Optional("mark_all", default=False): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_mark_tx_reviewed(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        reviewed = set(hub.history_store.data.get("reviewed_tx_ids") or [])
        if msg.get("mark_all"):
            for tx in (hub.data or {}).get(
                "transactions"
            ) or hub.history_store.get_all_transactions():
                if tx.get("id"):
                    reviewed.add(str(tx["id"]))
        for tid in msg.get("tx_ids") or []:
            reviewed.add(str(tid))
        hub.history_store.data["reviewed_tx_ids"] = sorted(reviewed)
        await hub.history_store.async_save()
        connection.send_result(msg["id"], {"ok": True, "count": len(reviewed)})

    for cmd in (
        ws_add_manual_tx,
        ws_delete_manual_tx,
        ws_set_recurring_rule,
        ws_delete_recurring_rule,
        ws_import_from_mm,
        ws_remove_mm_entry,
        ws_export_to_mm,
        ws_set_position_tag,
        ws_set_goal,
        ws_delete_goal,
        ws_informer_lookup,
        ws_mark_tx_reviewed,
    ):
        websocket_api.async_register_command(hass, cmd)
