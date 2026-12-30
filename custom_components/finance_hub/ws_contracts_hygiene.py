# mypy: disable-error-code="dict-item"
"""WebSocket commands for contract lifecycle, reimbursements, transfer pairing, review queue, life areas & tax."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from .const import DOMAIN
from .hub_coordinator import HUB_COORDINATOR_KEY

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _get_hub(hass: HomeAssistant) -> Any:
    return hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)


def _normalize_key(raw: str) -> str:
    return " ".join(str(raw or "").strip().lower().split())


def async_register_contracts_hygiene_ws(hass: HomeAssistant, websocket_api: Any) -> None:
    """Register Wave 1 & Wave 2 contract, hygiene, life-area, and tax WS commands."""

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/contract_update",
            vol.Required("merchant_key"): str,
            vol.Optional("status"): vol.In(
                ["suggested", "confirmed", "rejected", "cancelled"]
            ),
            vol.Optional("share_pct"): vol.All(
                vol.Coerce(float), vol.Range(min=0.0, max=100.0)
            ),
            vol.Optional("manual_amount"): vol.Any(vol.Coerce(float), None),
            vol.Optional("manual_cadence"): vol.Any(
                vol.In(
                    [
                        "weekly",
                        "biweekly",
                        "four_weekly",
                        "monthly",
                        "bimonthly",
                        "quarterly",
                        "semiannual",
                        "yearly",
                    ]
                ),
                None,
            ),
            vol.Optional("term_months"): vol.Any(vol.Coerce(int), None),
            vol.Optional("notice_period_days"): vol.Any(vol.Coerce(int), None),
            vol.Optional("auto_renew_months"): vol.Any(vol.Coerce(int), None),
            vol.Optional("contract_end_date"): vol.Any(str, None),
            vol.Optional("start_date"): vol.Any(str, None),
            vol.Optional("contract_number"): str,
            vol.Optional("notes"): str,
            vol.Optional("remind_cancellation"): bool,
            vol.Optional("insurance_meta"): dict,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_contract_update(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = _get_hub(hass)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        mkey = _normalize_key(msg["merchant_key"])
        contracts_meta = hub.history_store.data.setdefault("contracts_meta", {})
        entry = dict(contracts_meta.get(mkey) or {})
        for field in (
            "status",
            "share_pct",
            "manual_amount",
            "manual_cadence",
            "term_months",
            "notice_period_days",
            "auto_renew_months",
            "contract_end_date",
            "start_date",
            "contract_number",
            "notes",
            "remind_cancellation",
            "insurance_meta",
        ):
            if field in msg:
                entry[field] = msg[field]
        contracts_meta[mkey] = entry
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "merchant_key": mkey, "meta": entry})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/contract_merge",
            vol.Required("contract_key"): str,
            vol.Required("candidate_key"): str,
            vol.Required("accept"): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_contract_merge(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = _get_hub(hass)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        ck = _normalize_key(msg["contract_key"])
        cand = _normalize_key(msg["candidate_key"])
        contracts_meta = hub.history_store.data.setdefault("contracts_meta", {})
        entry = dict(contracts_meta.get(ck) or {})
        if msg["accept"]:
            aliases = list(dict.fromkeys([*(entry.get("aliases") or []), cand]))
            entry["aliases"] = aliases
        else:
            rejected = list(dict.fromkeys([*(entry.get("rejected_aliases") or []), cand]))
            entry["rejected_aliases"] = rejected
        contracts_meta[ck] = entry
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/tx_reimbursement",
            vol.Required("tx_id"): str,
            vol.Required("enabled"): bool,
            vol.Optional("category"): str,
            vol.Optional("contract_key"): vol.Any(str, None),
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_tx_reimbursement(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = _get_hub(hass)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        reimbs = hub.history_store.data.setdefault("reimbursements", {})
        tid = str(msg["tx_id"]).strip()
        if msg["enabled"]:
            reimbs[tid] = {
                "category": str(msg.get("category") or "Other").strip(),
                "contract_key": _normalize_key(msg["contract_key"]) if msg.get("contract_key") else None,
            }
        else:
            reimbs.pop(tid, None)
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "reimbursements_count": len(reimbs)})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/transfer_pair",
            vol.Required("action"): vol.In(["confirm", "reject", "unlink"]),
            vol.Required("out_id"): str,
            vol.Required("in_id"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_transfer_pair(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = _get_hub(hass)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        oid, iid = str(msg["out_id"]).strip(), str(msg["in_id"]).strip()
        pairs: list[dict[str, Any]] = list(hub.history_store.data.get("transfer_pairs") or [])
        rejected: list[str] = list(hub.history_store.data.get("rejected_transfer_pairs") or [])
        pair_key = f"{oid}|{iid}"
        if msg["action"] == "confirm":
            if not any(p.get("out_id") == oid and p.get("in_id") == iid for p in pairs):
                pairs.append({"out_id": oid, "in_id": iid, "manual": True})
            rejected = [r for r in rejected if r not in (pair_key, f"{iid}|{oid}")]
        elif msg["action"] == "reject":
            pairs = [p for p in pairs if not (p.get("out_id") == oid and p.get("in_id") == iid)]
            if pair_key not in rejected:
                rejected.append(pair_key)
        else:
            pairs = [p for p in pairs if not (p.get("out_id") == oid and p.get("in_id") == iid)]
        hub.history_store.data["transfer_pairs"] = pairs
        hub.history_store.data["rejected_transfer_pairs"] = rejected
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/unclear_action",
            vol.Required("merchant_key"): str,
            vol.Required("action"): vol.In(["categorize", "hide", "unhide"]),
            vol.Optional("category"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_unclear_action(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = _get_hub(hass)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        mkey = _normalize_key(msg["merchant_key"])
        hidden: list[str] = list(hub.history_store.data.get("hidden_merchants") or [])
        if msg["action"] == "categorize" and msg.get("category"):
            hub.history_store.set_category_rule(mkey, str(msg["category"]))
            hidden = [h for h in hidden if _normalize_key(h) != mkey]
        elif msg["action"] == "hide":
            if mkey not in {_normalize_key(h) for h in hidden}:
                hidden.append(mkey)
        elif msg["action"] == "unhide":
            hidden = [h for h in hidden if _normalize_key(h) != mkey]
        hub.history_store.data["hidden_merchants"] = hidden
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/toggle_account_hidden",
            vol.Required("account_id"): str,
            vol.Required("hidden"): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_toggle_account_hidden(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = _get_hub(hass)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        acc_id = str(msg["account_id"]).strip()
        hidden = [str(a) for a in (hub.history_store.data.get("hidden_accounts") or []) if str(a) != acc_id]
        if msg["hidden"] and acc_id:
            hidden.append(acc_id)
        hub.history_store.data["hidden_accounts"] = hidden
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "hidden_accounts": hidden})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/life_area_upsert",
            vol.Optional("area_id"): str,
            vol.Required("name"): str,
            vol.Optional("emoji"): str,
            vol.Optional("categories"): list,
            vol.Optional("contract_keys"): list,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_life_area_upsert(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = _get_hub(hass)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        areas: list[dict[str, Any]] = list(hub.history_store.data.get("life_areas") or [])
        area_id = str(msg.get("area_id") or f"area_{uuid.uuid4().hex[:8]}")
        item = {
            "id": area_id,
            "name": str(msg["name"]).strip()[:60],
            "emoji": str(msg.get("emoji") or "📌").strip()[:8],
            "categories": [str(c).strip() for c in (msg.get("categories") or []) if str(c).strip()],
            "contract_keys": [_normalize_key(c) for c in (msg.get("contract_keys") or []) if str(c).strip()],
        }
        replaced = False
        for idx, existing in enumerate(areas):
            if existing.get("id") == area_id:
                areas[idx] = item
                replaced = True
                break
        if not replaced:
            areas.append(item)
        hub.history_store.data["life_areas"] = areas
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "area": item})

    @websocket_api.websocket_command(
        {"type": "finance_hub/life_area_delete", vol.Required("area_id"): str}
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_life_area_delete(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = _get_hub(hass)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        areas = [a for a in (hub.history_store.data.get("life_areas") or []) if a.get("id") != msg["area_id"]]
        hub.history_store.data["life_areas"] = areas
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/tax_override",
            vol.Required("tx_id"): str,
            vol.Required("mode"): vol.In(["include", "exclude", "auto"]),
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_tax_override(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = _get_hub(hass)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        await hub.history_store.async_load()
        overrides = dict(hub.history_store.data.get("tax_overrides") or {})
        tid = str(msg["tx_id"]).strip()
        if msg["mode"] == "auto":
            overrides.pop(tid, None)
        else:
            overrides[tid] = msg["mode"]
        hub.history_store.data["tax_overrides"] = overrides
        await hub.history_store.async_save()
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/suggest_category",
            vol.Required("text"): str,
            vol.Optional("tx_type", default="expense"): vol.In(["expense", "income", "transfer"]),
        }
    )
    @websocket_api.async_response
    async def ws_suggest_category(
        _hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        from .merchant_logos import suggest_everyday_category

        cat = suggest_everyday_category(msg["text"], msg.get("tx_type", "expense"))
        connection.send_result(msg["id"], {"category": cat})

    for cmd in (
        ws_contract_update,
        ws_contract_merge,
        ws_tx_reimbursement,
        ws_transfer_pair,
        ws_unclear_action,
        ws_toggle_account_hidden,
        ws_life_area_upsert,
        ws_life_area_delete,
        ws_tax_override,
        ws_suggest_category,
    ):
        websocket_api.async_register_command(hass, cmd)
