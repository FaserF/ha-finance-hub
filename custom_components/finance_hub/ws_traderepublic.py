"""Trade Republic authentication WebSocket handlers for Finance Hub."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_PIN,
    CONF_TR_DEVICE_ID,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from .hub_coordinator import HUB_COORDINATOR_KEY
from .traderepublic_api import CannotConnectError, InvalidAuthError, OTPRequiredError
from .traderepublic_auth import (
    async_web_login_init,
    async_web_login_verify,
    create_tr_http_session,
    generate_device_id,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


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
            and (entry_id is None or entry.entry_id == entry_id)
        ):
            return coord
    return None


def _apply_tr_tokens(
    hass: HomeAssistant,
    coord: Any,
    session_token: str,
    refresh_token: str = "",
    phone_number: str = "",
    pin: str = "",
    device_id: str = "",
) -> None:
    entry = coord.config_entry
    effective_device_id = (
        device_id.strip()
        or str(entry.data.get(CONF_TR_DEVICE_ID) or "")
        or generate_device_id()
    )
    new_data = {
        **entry.data,
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE,
        CONF_TR_SESSION_TOKEN: session_token,
        CONF_TR_DEVICE_ID: effective_device_id,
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
        keeper.clear_auth_rejected()
        keeper.update_tokens(
            session_token, refresh_token or None, device_id=effective_device_id
        )


def async_register_tr_ws(hass: HomeAssistant, websocket_api: Any) -> None:
    """Register Trade Republic login/cookie WebSocket commands."""

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/tr_login_init",
            vol.Required("phone_number"): str,
            vol.Required("pin"): str,
            vol.Optional("entry_id"): str,
            vol.Optional("device_id"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_tr_login_init(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        coord = _get_tr_coord(hass, msg.get("entry_id"))
        existing_dev = (
            str(coord.config_entry.data.get(CONF_TR_DEVICE_ID) or "")
            if coord is not None
            else ""
        )
        device_id = (
            str(msg.get("device_id") or "").strip()
            or existing_dev
            or generate_device_id()
        )
        try:
            async with create_tr_http_session() as tr_session:
                res = await async_web_login_init(
                    tr_session,
                    msg["phone_number"],
                    msg["pin"],
                    device_id=device_id,
                )
        except (InvalidAuthError, CannotConnectError) as err:
            _LOGGER.warning("TR Copilot login_init failed: %s", err)
            connection.send_error(msg["id"], "login_failed", str(err))
            return
        process_id = str(res["processId"])
        hass.data.setdefault(DOMAIN, {}).setdefault("_tr_login_devices", {})[
            process_id
        ] = device_id
        connection.send_result(
            msg["id"],
            {
                "process_id": process_id,
                "device_id": device_id,
                "required_action": res.get("requiredAction", "DEVICE_CONFIRMATION"),
            },
        )

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/tr_login_verify",
            vol.Required("process_id"): str,
            vol.Optional("code", default=""): str,
            vol.Optional("phone_number", default=""): str,
            vol.Optional("pin", default=""): str,
            vol.Optional("entry_id"): str,
            vol.Optional("device_id"): str,
        }
    )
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
        process_id = str(msg["process_id"])
        pending_devices = hass.data.setdefault(DOMAIN, {}).setdefault(
            "_tr_login_devices", {}
        )
        device_id = (
            str(pending_devices.pop(process_id, "") or "")
            or str(msg.get("device_id") or "").strip()
            or str(coord.config_entry.data.get(CONF_TR_DEVICE_ID) or "")
            or generate_device_id()
        )
        try:
            async with create_tr_http_session() as tr_session:
                tokens = await async_web_login_verify(
                    tr_session,
                    process_id,
                    msg.get("code", ""),
                    device_id=device_id,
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
            device_id=device_id,
        )
        keeper = hass.data.get(DOMAIN, {}).get(
            f"{coord.config_entry.entry_id}_tr_keeper"
        )
        if keeper is not None:
            await keeper.async_save_tokens()
        await coord.async_request_refresh()
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is not None:
            await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/tr_set_cookie",
            vol.Required("session_token"): str,
            vol.Optional("refresh_token", default=""): str,
            vol.Optional("entry_id"): str,
        }
    )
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
        keeper = hass.data.get(DOMAIN, {}).get(
            f"{coord.config_entry.entry_id}_tr_keeper"
        )
        if keeper is not None:
            await keeper.async_save_tokens()
        await coord.async_request_refresh()
        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is not None:
            await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True})

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/tr_addon_status",
            vol.Optional("entry_id"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_tr_addon_status(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        """Auto-probe the Trade Republic companion add-on and return its live status."""
        from .const import (
            CONF_TR_ADDON_HOST,
            CONF_TR_ADDON_PORT,
            CONF_TR_ADDON_TOKEN,
            CONF_TR_ADDON_URL,
            CONF_TR_AUTH_MODE,
            DEFAULT_TR_ADDON_HOST,
            DEFAULT_TR_ADDON_PORT,
            DEFAULT_TR_AUTH_MODE,
        )
        from .traderepublic_addon import TradeRepublicAddonClient

        coord = _get_tr_coord(hass, msg.get("entry_id"))
        entry = getattr(coord, "config_entry", None) if coord is not None else None
        opts = {**(entry.data if entry else {}), **(entry.options if entry else {})}
        auth_mode = str(opts.get(CONF_TR_AUTH_MODE) or DEFAULT_TR_AUTH_MODE)
        async with TradeRepublicAddonClient(
            addon_url=str(opts.get(CONF_TR_ADDON_URL) or ""),
            addon_host=str(opts.get(CONF_TR_ADDON_HOST) or DEFAULT_TR_ADDON_HOST),
            addon_port=int(opts.get(CONF_TR_ADDON_PORT) or DEFAULT_TR_ADDON_PORT),
            addon_token=str(opts.get(CONF_TR_ADDON_TOKEN) or ""),
        ) as client:
            found_url, status = await client.async_probe_status()
        if coord is not None:
            coord.addon_detected = bool(found_url)
            coord.addon_url = found_url or ""
            coord.addon_logged_in = bool(status and status.get("is_logged_in"))
        connection.send_result(
            msg["id"],
            {
                "detected": bool(found_url),
                "url": found_url or "",
                "is_logged_in": bool(status and status.get("is_logged_in")),
                "ws_connected": bool(
                    status
                    and (status.get("ws_connected") or status.get("ws_authenticated"))
                ),
                "version": str(
                    (status or {}).get("version")
                    or (status or {}).get("addon_version")
                    or ""
                ),
                "auth_mode": auth_mode,
            },
        )

    @websocket_api.websocket_command(
        {
            "type": "finance_hub/tr_qr_code",
            vol.Optional("addon_url", default=""): str,
            vol.Optional("force_refresh", default=False): bool,
            vol.Optional("entry_id"): str,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_tr_qr_code(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        """Auto-probe companion add-on and fetch QR login image."""
        from .const import (
            CONF_TR_ADDON_HOST,
            CONF_TR_ADDON_PORT,
            CONF_TR_ADDON_TOKEN,
            CONF_TR_ADDON_URL,
            DEFAULT_TR_ADDON_HOST,
            DEFAULT_TR_ADDON_PORT,
        )
        from .traderepublic_addon import (
            TradeRepublicAddonClient,
            build_configured_addon_hosts,
            is_allowed_addon_url,
        )

        coord = _get_tr_coord(hass, msg.get("entry_id"))
        entry = getattr(coord, "config_entry", None) if coord is not None else None
        opts = {**(entry.data if entry else {}), **(entry.options if entry else {})}
        configured_url = str(opts.get(CONF_TR_ADDON_URL) or "").strip()
        configured_host = str(opts.get(CONF_TR_ADDON_HOST) or DEFAULT_TR_ADDON_HOST)
        caller_url = str(msg.get("addon_url") or "").strip()
        if caller_url:
            allowed_hosts = build_configured_addon_hosts(
                configured_url, configured_host
            )
            if not is_allowed_addon_url(caller_url, allowed_hosts=allowed_hosts):
                _LOGGER.warning(
                    "Rejected disallowed TR add-on URL from ws_tr_qr_code: %s",
                    caller_url,
                )
                connection.send_error(
                    msg["id"],
                    "invalid_url",
                    "Disallowed Trade Republic add-on URL",
                )
                return
        explicit_url = caller_url or configured_url
        async with TradeRepublicAddonClient(
            addon_url=configured_url,
            addon_host=configured_host,
            addon_port=int(opts.get(CONF_TR_ADDON_PORT) or DEFAULT_TR_ADDON_PORT),
            addon_token=str(opts.get(CONF_TR_ADDON_TOKEN) or ""),
        ) as client:
            found_url, payload = await client.async_fetch_qr(
                force_refresh=bool(msg.get("force_refresh")),
                preferred_url=explicit_url,
            )
        if not found_url:
            connection.send_result(
                msg["id"],
                {
                    "success": False,
                    "qr_code": None,
                    "is_logged_in": False,
                    "addon_detected": False,
                    "error": "addon_unreachable",
                    "message": (
                        "Trade Republic companion add-on not detected. "
                        "Install/start the add-on or use Phone + PIN / Cookie fallback."
                    ),
                },
            )
            return
        if coord is not None:
            coord.addon_detected = True
            coord.addon_url = found_url
            coord.addon_logged_in = bool(payload and payload.get("is_logged_in"))
        if payload is None:
            connection.send_result(
                msg["id"],
                {
                    "success": False,
                    "qr_code": None,
                    "is_logged_in": False,
                    "addon_detected": True,
                    "addon_url": found_url,
                    "error": "qr_unavailable",
                },
            )
            return
        connection.send_result(
            msg["id"],
            {
                "success": bool(payload.get("success")),
                "qr_code": payload.get("qr_code"),
                "is_logged_in": bool(payload.get("is_logged_in")),
                "addon_detected": True,
                "addon_url": found_url,
            },
        )

    websocket_api.async_register_command(hass, ws_tr_login_init)
    websocket_api.async_register_command(hass, ws_tr_login_verify)
    websocket_api.async_register_command(hass, ws_tr_set_cookie)
    websocket_api.async_register_command(hass, ws_tr_addon_status)
    websocket_api.async_register_command(hass, ws_tr_qr_code)
