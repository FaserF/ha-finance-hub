"""Helpers for Trade Republic config/reauth flow state & token persistence."""

from __future__ import annotations

from typing import Any

from .const import (
    CONF_TR_ADDON_HOST,
    CONF_TR_ADDON_PORT,
    CONF_TR_ADDON_URL,
    CONF_TR_DEVICE_ID,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    DEFAULT_TR_ADDON_PORT,
    DOMAIN,
)


def seed_tr_reauth_attrs(flow: Any, entry: Any) -> None:
    """Populate phone and add-on connection attributes on a flow from a config entry."""
    if entry is None:
        return
    if not getattr(flow, "_tr_phone", ""):
        flow._tr_phone = str(entry.data.get(CONF_TR_PHONE_NUMBER, ""))
    if not getattr(flow, "_tr_addon_host", ""):
        flow._tr_addon_host = str(
            entry.options.get(
                CONF_TR_ADDON_HOST, entry.data.get(CONF_TR_ADDON_HOST, "")
            )
            or ""
        ).strip()
    if not getattr(flow, "_tr_addon_port", 0):
        flow._tr_addon_port = int(
            entry.options.get(
                CONF_TR_ADDON_PORT,
                entry.data.get(CONF_TR_ADDON_PORT, DEFAULT_TR_ADDON_PORT),
            )
            or DEFAULT_TR_ADDON_PORT
        )
    if not getattr(flow, "_tr_addon_url", ""):
        flow._tr_addon_url = str(
            entry.options.get(CONF_TR_ADDON_URL, entry.data.get(CONF_TR_ADDON_URL, ""))
            or ""
        ).strip()


async def async_apply_tr_reauth_tokens(
    hass: Any,
    entry: Any,
    *,
    new_data: dict[str, Any],
    session_token: str,
    refresh_token: str,
    device_id: str,
) -> None:
    """Update a reauthenticated TR entry, reset keeper, persist tokens, and reload."""
    hass.data.setdefault(DOMAIN, {}).setdefault("_ignore_next_reload", set()).add(
        entry.entry_id
    )
    hass.config_entries.async_update_entry(entry, data=new_data)
    keeper = hass.data.get(DOMAIN, {}).get(f"{entry.entry_id}_tr_keeper")
    if keeper is not None:
        keeper.clear_auth_rejected()
        keeper.update_tokens(session_token, refresh_token or None, device_id=device_id)
        await keeper.async_save_tokens()
    else:
        from .mariadb_kv import HubStore

        tok_store = HubStore(hass, 1, f"{DOMAIN}_tr_tokens_{entry.entry_id}")
        await tok_store.async_save(
            {
                CONF_TR_SESSION_TOKEN: session_token,
                CONF_TR_REFRESH_TOKEN: refresh_token,
                CONF_TR_DEVICE_ID: device_id,
            }
        )
    from .config_flow_fints import clear_auth_repair_issues

    clear_auth_repair_issues(hass, entry.entry_id)
    await hass.config_entries.async_reload(entry.entry_id)


def tr_addon_error_for_state(addon_state: str) -> str:
    """Map detected Trade Republic companion add-on state to a config flow error key."""
    if addon_state == "not_installed":
        return "addon_not_installed"
    if addon_state in ("stopped", "error"):
        return "addon_stopped"
    return "cannot_connect_addon"
