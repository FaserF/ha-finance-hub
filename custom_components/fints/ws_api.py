"""WebSocket API for the FinTS Copilot embedded panel."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import callback

from .const import DOMAIN
from .hub_coordinator import HUB_COORDINATOR_KEY

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

DATA_WS_REGISTERED = f"{DOMAIN}_ws_registered"


@callback
def async_setup_ws_api(hass: HomeAssistant) -> None:
    """Register FinTS Copilot WebSocket commands once."""
    if DATA_WS_REGISTERED in hass.data:
        return
    try:
        from homeassistant.components import websocket_api
    except ImportError:
        return

    @websocket_api.websocket_command({vol.Required("type"): "fints/copilot_snapshot"})
    @websocket_api.async_response
    async def ws_copilot_snapshot(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        domain_data = hass.data.get(DOMAIN, {})
        hub = domain_data.get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "FinTS Hub is not loaded")
            return
        data = hub.data or {}
        accounts: list[dict[str, Any]] = []
        for entry_id, coord in domain_data.items():
            if (
                entry_id == HUB_COORDINATOR_KEY
                or not hasattr(coord, "data")
                or not coord.data
            ):
                continue
            bank = str(coord.data.get("bank_name") or "FinTS")
            conn_type = str(getattr(coord, "connection_type", "fints"))
            for acc in (coord.data.get("accounts") or {}).values():
                accounts.append(
                    {
                        "name": str(acc.get("name") or acc.get("iban") or "Account"),
                        "bank": bank,
                        "type": conn_type,
                        "balance": float(acc.get("balance") or 0),
                        "currency": str(acc.get("currency") or "EUR"),
                        "online": bool(getattr(coord, "last_update_success", True)),
                    }
                )
        snapshots = hub.history_store.get_recent_snapshots(365)
        txs = hub.history_store.get_all_transactions()[:100]
        connection.send_result(
            msg["id"],
            {
                "portfolio": data.get("portfolio", {}),
                "analytics": data.get("analytics", {}),
                "xray": data.get("xray", {}),
                "snapshots": snapshots,
                "accounts": accounts,
                "transactions": txs,
            },
        )

    @websocket_api.websocket_command({vol.Required("type"): "fints/sync_now"})
    @websocket_api.async_response
    async def ws_sync_now(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "FinTS Hub is not loaded")
            return
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    websocket_api.async_register_command(hass, ws_copilot_snapshot)
    websocket_api.async_register_command(hass, ws_sync_now)
    hass.data[DATA_WS_REGISTERED] = True
