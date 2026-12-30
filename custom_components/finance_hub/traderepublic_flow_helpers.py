"""Helpers for Trade Republic config/reauth flow state & token persistence."""

from __future__ import annotations

import re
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

TR_QR_LOADING_SVG = (
    "data:image/svg+xml;base64,"
    "PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHdpZHRoPScyMjAnIGhlaWdodD0nMjIwJy"
    "B2aWV3Qm94PScwIDAgMjIwIDIyMCc+PHJlY3Qgd2lkdGg9JzIyMCcgaGVpZ2h0PScyMjAnIGZpbGw9JyMxZTI5M2In"
    "IHJ4PScxMicvPjx0ZXh0IHg9JzUwJScgeT0nNDUlJyBkb21pbmFudC1iYXNlbGluZT0nbWlkZGxlJy"
    "B0ZXh0LWFuY2hvcj0nbWlkZGxlJyBmaWxsPScjOTRhM2I4JyBmYW1pbHktZmFtaWx5PSdzYW5zLXNlcmlmJy"
    "Bmb250LXNpemU9JzE0Jz5Mb2FkaW5nIFFSIGNvZGUuLi48L3RleHQ+PHRleHQgeD0nNTAlJyB5PSc2MCUn"
    "IGRvbWluYW50LWJhc2VsaW5lPSdtaWRkbGUnIHRleHQtYW5jaG9yPSdtaWRkbGUnIGZpbGw9JyM2NDc0OGIn"
    "IGZhbWlseS1mYW1pbHk9J3NhbnMtc2VyaWYnIGZvbnQtc2l6ZT0nMTInPlBsZWFzZSB3YWl0IG9yIGNsaWNr"
    "IFN1Ym1pdDwvdGV4dD48L3N2Zz4="
)

_ADDON_SLUG_RE = re.compile(r"^[a-f0-9]{6,12}[-_]traderepublic$", re.IGNORECASE)


def normalize_tr_phone(raw_phone: str) -> tuple[str, bool]:
    """Normalize phone number to E.164-like format and validate digit length."""
    cleaned = (
        (raw_phone or "")
        .strip()
        .replace(" ", "")
        .replace("-", "")
        .replace("/", "")
    )
    if cleaned.startswith("00"):
        normalized = f"+{cleaned[2:]}"
    elif cleaned.startswith("+"):
        normalized = cleaned
    elif cleaned.startswith("0") and len(cleaned) >= 9:
        normalized = f"+49{cleaned[1:]}"
    elif cleaned:
        normalized = f"+{cleaned}"
    else:
        normalized = ""
    digits_only = "".join(ch for ch in normalized if ch.isdigit())
    is_valid = normalized.startswith("+") and 7 <= len(digits_only) <= 15
    return normalized, is_valid


def resolve_tr_addon_ingress_url(addon_host: str, addon_url: str) -> str:
    """Return HA Ingress path for a Supervisor TR add-on host, or fall back to addon_url."""
    host = (addon_host or "").strip()
    if _ADDON_SLUG_RE.match(host):
        return f"/hassio/ingress/{host.replace('-', '_')}"
    return (addon_url or "").strip()


def map_tr_addon_login_error(status: int, body: dict[str, Any] | None) -> str:
    """Map add-on login HTTP status and JSON body to a config flow error key."""
    if status == 0:
        return "cannot_connect_addon"
    if status == 504:
        return "addon_login_timeout"
    if status == 426:
        return "addon_api_outdated"
    err_raw = ""
    if isinstance(body, dict):
        err_raw = f"{body.get('error', '')} {body.get('detail', '')}".lower()
    if "addon_login_timeout" in err_raw:
        return "addon_login_timeout"
    if any(tok in err_raw for tok in ("timeout", "expired", "2 minutes")):
        return "timeout_expired"
    if status in (405, 422) or any(
        tok in err_raw for tok in ("missing", "header", "waf")
    ):
        return "addon_api_error"
    if status == 400:
        return "invalid_auth"
    if any(tok in err_raw for tok in ("invalid", "pin", "number")):
        return "invalid_auth"
    return "addon_api_error"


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
