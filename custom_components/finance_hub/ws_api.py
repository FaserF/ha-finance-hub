"""WebSocket API for the Finance & Banking Copilot embedded panel."""

from __future__ import annotations

import base64
import json
import logging
import time
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import callback

from .analytics import enrich_transactions
from .const import (
    CONF_CONNECTION_TYPE,
    CONF_PIN,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from .helpers import mask_iban, mask_phone
from .history_store import parse_csv_transactions
from .hub_coordinator import HUB_COORDINATOR_KEY
from .providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)
from .providers.informer import async_resolve_informer
from .traderepublic_api import CannotConnectError, InvalidAuthError, OTPRequiredError
from .traderepublic_auth import async_web_login_init, async_web_login_verify
from .ws_moneymanager import async_register_moneymanager_ws

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
DATA_WS_REGISTERED = f"{DOMAIN}_ws_registered"


def _jwt_ttl(tok: str | None) -> int | None:
    if not tok or tok.count(".") < 2:
        return None
    try:
        p = tok.split(".")[1]
        p += "=" * (-len(p) % 4)
        exp = json.loads(base64.urlsafe_b64decode(p)).get("exp")
        return max(0, int(exp) - int(time.time())) if exp else None
    except Exception:  # noqa: BLE001
        return None


def _get_tr_coord(hass: HomeAssistant, entry_id: str | None = None) -> Any | None:
    domain_data = hass.data.get(DOMAIN, {})
    for eid, coord in domain_data.items():
        if (
            eid == HUB_COORDINATOR_KEY
            or str(eid).endswith("_tr_keeper")
            or str(eid).startswith("_")
        ):
            continue
        entry = getattr(coord, "config_entry", None)
        if (
            entry is not None
            and entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_TR_NATIVE
        ):
            if entry_id is None or entry.entry_id == entry_id:
                return coord
    return None


@callback
def async_setup_ws_api(hass: HomeAssistant) -> None:
    """Register Finance & Banking Copilot WebSocket commands once."""
    if DATA_WS_REGISTERED in hass.data:
        return
    try:
        from homeassistant.components import websocket_api
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
    except ImportError:
        return

    @websocket_api.websocket_command({"type": "finance_hub/copilot_snapshot"})
    @websocket_api.async_response
    async def ws_copilot_snapshot(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        domain_data = hass.data.get(DOMAIN, {})
        hub = domain_data.get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        data = hub.data or {}
        accounts: list[dict[str, Any]] = []
        connections: list[dict[str, Any]] = []
        tr_status: dict[str, Any] | None = None

        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.disabled_by is not None:
                continue
            ctype = str(entry.data.get(CONF_CONNECTION_TYPE) or "fints")
            if ctype == CONNECTION_TYPE_HUB:
                continue
            coord = domain_data.get(entry.entry_id)
            online = (
                bool(getattr(coord, "last_update_success", False)) if coord else False
            )
            connections.append(
                {
                    "entry_id": entry.entry_id,
                    "title": entry.title or ctype,
                    "type": ctype,
                    "online": online,
                }
            )
            if ctype == CONNECTION_TYPE_TR_NATIVE:
                cdata = (getattr(coord, "data", None) or {}) if coord else {}
                keeper = domain_data.get(f"{entry.entry_id}_tr_keeper")
                masked_phone = mask_phone(entry.data.get(CONF_TR_PHONE_NUMBER, ""))
                tr_status = {
                    "entry_id": entry.entry_id,
                    "phone_number": masked_phone,
                    "has_session": bool(entry.data.get(CONF_TR_SESSION_TOKEN)),
                    "has_refresh": bool(entry.data.get(CONF_TR_REFRESH_TOKEN)),
                    "session_ttl": _jwt_ttl(entry.data.get(CONF_TR_SESSION_TOKEN)),
                    "refresh_ttl": _jwt_ttl(entry.data.get(CONF_TR_REFRESH_TOKEN)),
                    "keep_alive_ok": bool(getattr(keeper, "last_ok", False)),
                    "exemption_total": float(cdata.get("exemption_total") or 0),
                    "exemption_used": float(cdata.get("exemption_used") or 0),
                    "savings_plans_count": int(cdata.get("savings_plans_count") or 0),
                }
                accounts.append(
                    {
                        "name": f"Trade Republic Cash ({masked_phone})"
                        if masked_phone
                        else "Trade Republic Cash",
                        "bank": "Trade Republic",
                        "type": ctype,
                        "balance": float(cdata.get("available_cash") or 0),
                        "currency": "EUR",
                        "online": online,
                    }
                )
                continue

            if coord is None or not getattr(coord, "data", None):
                continue
            cdata = coord.data
            if ctype == CONNECTION_TYPE_TRADING212:
                accounts.append(
                    {
                        "name": entry.title or "Trading 212 Cash",
                        "bank": "Trading 212",
                        "type": ctype,
                        "balance": float(cdata.get("free_cash") or 0),
                        "currency": str(cdata.get("currency") or "EUR"),
                        "online": online,
                    }
                )
                continue
            if ctype == CONNECTION_TYPE_ALPACA:
                accounts.append(
                    {
                        "name": entry.title or "Alpaca Cash",
                        "bank": "Alpaca Markets",
                        "type": ctype,
                        "balance": float(cdata.get("cash") or 0),
                        "currency": str(cdata.get("currency") or "USD"),
                        "online": online,
                    }
                )
                continue
            if ctype == CONNECTION_TYPE_FINANZFLUSS:
                for acc in cdata.get("accounts") or []:
                    if not isinstance(acc, dict):
                        continue
                    accounts.append(
                        {
                            "name": str(acc.get("name") or "Finanzfluss Account"),
                            "bank": str(
                                acc.get("institution")
                                or acc.get("bank_name")
                                or "Finanzfluss"
                            ),
                            "type": ctype,
                            "balance": float(acc.get("balance") or 0),
                            "currency": str(acc.get("currency") or "EUR"),
                            "online": online,
                        }
                    )
                continue
            if ctype == CONNECTION_TYPE_MONEYMANAGER:
                for item in (cdata.get("dashboard_data") or {}).get("assetRatio") or []:
                    if not isinstance(item, dict) or not item.get("assetName"):
                        continue
                    accounts.append(
                        {
                            "name": str(item["assetName"]),
                            "bank": "MoneyManager",
                            "type": ctype,
                            "balance": float(str(item.get("assetMoney") or 0).replace(",", "") or 0),
                            "currency": "EUR",
                            "online": bool(getattr(coord, "server_available", False)),
                        }
                    )
                continue
            bank = str(cdata.get("bank_name") or entry.title or "FinTS")
            for acc in (coord.data.get("accounts") or {}).values():
                acc_label = str(
                    acc.get("product_name")
                    or acc.get("name")
                    or mask_iban(acc.get("iban"))
                    or "Account"
                )
                accounts.append(
                    {
                        "name": acc_label,
                        "bank": bank,
                        "type": ctype,
                        "balance": float(acc.get("balance") or 0),
                        "currency": str(acc.get("currency") or "EUR"),
                        "online": online,
                    }
                )

        snapshots = hub.history_store.get_recent_snapshots(365)
        raw_txs = (data.get("transactions") or hub.history_store.get_all_transactions())[:200]
        txs = enrich_transactions(
            raw_txs,
            own_ibans=set(data.get("own_ibans") or []),
            own_names=set(data.get("own_names") or []),
            custom_rules=list(hub.history_store.data.get("category_rules") or []),
        )
        manual_accounts = [
            {
                **acc,
                "iban": mask_iban(acc.get("iban")) if acc.get("iban") else "",
            }
            for acc in (hub.history_store.data.get("manual_accounts") or {}).values()
            if isinstance(acc, dict)
        ]
        connection.send_result(
            msg["id"],
            {
                "portfolio": data.get("portfolio", {}),
                "analytics": data.get("analytics", {}),
                "xray": data.get("xray", {}),
                "plus": data.get("plus", {}),
                "inflation_source": data.get("inflation_source", ""),
                "snapshots": snapshots,
                "accounts": accounts,
                "manual_accounts": manual_accounts,
                "category_rules": list(
                    hub.history_store.data.get("category_rules") or []
                ),
                "budgets": dict(hub.history_store.data.get("budgets") or {}),
                "connections": connections,
                "traderepublic": tr_status,
                "transactions": txs,
                "reviewed_tx_ids": list(
                    hub.history_store.data.get("reviewed_tx_ids") or []
                ),
            },
        )

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/set_position_tag",
            vol.Required("identifier"): str,
            vol.Required("tag"): str,
        }
    )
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
            for tx in (hub.data or {}).get("transactions") or hub.history_store.get_all_transactions():
                if tx.get("id"):
                    reviewed.add(str(tx["id"]))
        for tid in msg.get("tx_ids") or []:
            reviewed.add(str(tid))
        hub.history_store.data["reviewed_tx_ids"] = sorted(reviewed)
        await hub.history_store.async_save()
        connection.send_result(msg["id"], {"ok": True, "count": len(reviewed)})

    @websocket_api.websocket_command({"type": "finance_hub/sync_now"})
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
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    login_init_schema: dict[Any, Any] = {
        "type": "finance_hub/tr_login_init",
        vol.Required("phone_number"): str,
        vol.Required("pin"): str,
    }

    @websocket_api.websocket_command(login_init_schema)
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_tr_login_init(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        session = async_get_clientsession(hass)
        try:
            res = await async_web_login_init(session, msg["phone_number"], msg["pin"])
        except (InvalidAuthError, CannotConnectError) as err:
            _LOGGER.warning("TR Copilot login_init failed: %s", err)
            connection.send_error(msg["id"], "login_failed", str(err))
            return
        connection.send_result(
            msg["id"],
            {
                "process_id": res["processId"],
                "required_action": res.get("requiredAction", "DEVICE_CONFIRMATION"),
            },
        )

    def _apply_tr_tokens(
        hass: HomeAssistant,
        coord: Any,
        session_token: str,
        refresh_token: str = "",
        phone_number: str = "",
        pin: str = "",
    ) -> None:
        entry = coord.config_entry
        new_data = {
            **entry.data,
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE,
            CONF_TR_SESSION_TOKEN: session_token,
        }
        if refresh_token:
            new_data[CONF_TR_REFRESH_TOKEN] = refresh_token
        if phone_number:
            new_data[CONF_TR_PHONE_NUMBER] = phone_number
        if pin:
            new_data[CONF_PIN] = pin
        hass.data.setdefault(DOMAIN, {}).setdefault("_ignore_next_reload", set()).add(
            entry.entry_id
        )
        hass.config_entries.async_update_entry(entry, data=new_data)
        keeper = hass.data.get(DOMAIN, {}).get(f"{entry.entry_id}_tr_keeper")
        if keeper is not None:
            keeper.update_tokens(session_token, refresh_token or None)

    login_verify_schema: dict[Any, Any] = {
        "type": "finance_hub/tr_login_verify",
        vol.Required("process_id"): str,
        vol.Optional("code", default=""): str,
        vol.Optional("phone_number", default=""): str,
        vol.Optional("pin", default=""): str,
        vol.Optional("entry_id"): str,
    }

    @websocket_api.websocket_command(login_verify_schema)
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_tr_login_verify(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        coord = _get_tr_coord(hass, msg.get("entry_id"))
        if coord is None:
            connection.send_error(
                msg["id"], "not_ready", "No Trade Republic native entry"
            )
            return
        session = async_get_clientsession(hass)
        try:
            tokens = await async_web_login_verify(
                session, msg["process_id"], msg.get("code", "")
            )
        except (OTPRequiredError, InvalidAuthError, CannotConnectError) as err:
            _LOGGER.warning("TR Copilot login_verify failed: %s", err)
            connection.send_error(msg["id"], "verify_failed", str(err))
            return
        _apply_tr_tokens(
            hass,
            coord,
            tokens["session_token"],
            tokens.get("refresh_token", ""),
            msg.get("phone_number", ""),
            msg.get("pin", ""),
        )
        await coord.async_request_refresh()
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is not None:
            await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    set_cookie_schema: dict[Any, Any] = {
        "type": "finance_hub/tr_set_cookie",
        vol.Required("session_token"): str,
        vol.Optional("refresh_token", default=""): str,
        vol.Optional("entry_id"): str,
    }

    @websocket_api.websocket_command(set_cookie_schema)
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_tr_set_cookie(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        coord = _get_tr_coord(hass, msg.get("entry_id"))
        if coord is None:
            connection.send_error(
                msg["id"], "not_ready", "No Trade Republic native entry"
            )
            return
        tok = msg["session_token"].strip().strip('"').strip("'")
        rtok = str(msg.get("refresh_token") or "").strip().strip('"').strip("'")
        _apply_tr_tokens(hass, coord, tok, rtok)
        await coord.async_request_refresh()
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is not None:
            await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    upsert_manual_account_schema: dict[Any, Any] = {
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
                "other",
            ]
        ),
        vol.Optional("currency", default="EUR"): str,
        vol.Optional("iban", default=""): str,
        vol.Optional("interest_rate"): vol.Any(vol.Coerce(float), str, None),
    }

    @websocket_api.websocket_command(upsert_manual_account_schema)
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

    set_budget_schema: dict[Any, Any] = {
        "type": "finance_hub/set_budget",
        vol.Required("category"): str,
        vol.Required("monthly_limit"): vol.Coerce(float),
    }

    @websocket_api.websocket_command(set_budget_schema)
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

    set_category_rule_schema: dict[Any, Any] = {
        "type": "finance_hub/set_category_rule",
        vol.Required("pattern"): str,
        vol.Required("category"): str,
    }

    @websocket_api.websocket_command(set_category_rule_schema)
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

    set_asset_override_schema: dict[Any, Any] = {
        "type": "finance_hub/set_asset_override",
        vol.Required("identifier"): str,
        vol.Required("asset_class"): vol.In(["etf", "stock", "crypto", "other"]),
    }

    @websocket_api.websocket_command(set_asset_override_schema)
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

    import_transactions_schema: dict[Any, Any] = {
        "type": "finance_hub/import_transactions",
        vol.Required("account_id"): str,
        vol.Optional("source_type", default="generic_csv"): vol.In(
            ["ing_csv", "revolut_csv", "generic_csv", "json"]
        ),
        vol.Required("csv_content"): str,
    }

    @websocket_api.websocket_command(import_transactions_schema)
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

    websocket_api.async_register_command(hass, ws_copilot_snapshot)
    websocket_api.async_register_command(hass, ws_sync_now)
    websocket_api.async_register_command(hass, ws_tr_login_init)
    websocket_api.async_register_command(hass, ws_tr_login_verify)
    websocket_api.async_register_command(hass, ws_tr_set_cookie)
    websocket_api.async_register_command(hass, ws_upsert_manual_account)
    websocket_api.async_register_command(hass, ws_set_budget)
    websocket_api.async_register_command(hass, ws_set_category_rule)
    websocket_api.async_register_command(hass, ws_set_asset_override)
    websocket_api.async_register_command(hass, ws_import_transactions)
    websocket_api.async_register_command(hass, ws_mark_tx_reviewed)
    websocket_api.async_register_command(hass, ws_informer_lookup)
    websocket_api.async_register_command(hass, ws_set_goal)
    websocket_api.async_register_command(hass, ws_set_position_tag)
    async_register_moneymanager_ws(hass, websocket_api)
    hass.data[DATA_WS_REGISTERED] = True
