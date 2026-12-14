"""Automatic migration from standalone ha-traderepublic entries into ha-fints."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import storage

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    CONF_TR_INTEREST_RATE,
    CONF_TR_MIGRATED_FROM,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_TR_INTEREST_RATE,
    DEFAULT_TR_SCAN_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)
_MIGRATED_KEY = "_tr_entries_migrated"


async def async_migrate_legacy_traderepublic(hass: HomeAssistant) -> int:
    """Import active standalone traderepublic ConfigEntries into fints once."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get(_MIGRATED_KEY):
        return 0
    domain_data[_MIGRATED_KEY] = True

    tr_entries = [
        e
        for e in hass.config_entries.async_entries("traderepublic")
        if e.disabled_by is None
    ]
    if not tr_entries:
        return 0

    existing_phones = {
        str(e.data.get(CONF_TR_PHONE_NUMBER, "")).strip()
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_TR_NATIVE
    }

    migrated = 0
    for tr_entry in tr_entries:
        phone = str(tr_entry.data.get(CONF_TR_PHONE_NUMBER, "")).strip()
        if not phone or phone in existing_phones:
            continue

        session_tok = str(tr_entry.data.get(CONF_TR_SESSION_TOKEN, "") or "")
        refresh_tok = str(tr_entry.data.get(CONF_TR_REFRESH_TOKEN, "") or "")

        # Also check traderepublic_tokens_<entry_id> store if present
        tok_store: storage.Store[dict[str, Any]] = storage.Store(
            hass, 1, f"traderepublic_tokens_{tr_entry.entry_id}"
        )
        saved = await tok_store.async_load()
        if isinstance(saved, dict):
            refresh_tok = str(saved.get(CONF_TR_REFRESH_TOKEN) or refresh_tok)
            session_tok = str(saved.get(CONF_TR_SESSION_TOKEN) or session_tok)

        new_data: dict[str, Any] = {
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE,
            CONF_TR_PHONE_NUMBER: phone,
            CONF_PIN: str(tr_entry.data.get(CONF_PIN, "") or ""),
            CONF_TR_SESSION_TOKEN: session_tok,
            CONF_TR_REFRESH_TOKEN: refresh_tok,
            CONF_SCAN_INTERVAL: int(
                tr_entry.options.get(
                    CONF_SCAN_INTERVAL,
                    tr_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_TR_SCAN_INTERVAL),
                )
            ),
            CONF_TR_INTEREST_RATE: float(
                tr_entry.options.get(
                    CONF_TR_INTEREST_RATE,
                    tr_entry.data.get(CONF_TR_INTEREST_RATE, DEFAULT_TR_INTEREST_RATE),
                )
            ),
            CONF_TR_MIGRATED_FROM: tr_entry.entry_id,
        }

        await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": "import"},
            data=new_data,
        )
        await hass.config_entries.async_set_disabled_by(
            tr_entry.entry_id, ConfigEntryDisabler.USER
        )
        ir.async_create_issue(
            hass,
            DOMAIN,
            f"tr_migrated_to_fints_{tr_entry.entry_id}",
            is_fixable=False,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="tr_migrated_to_fints",
            translation_placeholders={"phone": phone},
        )
        existing_phones.add(phone)
        migrated += 1
        _LOGGER.info(
            "Migrated legacy traderepublic entry %s (%s) into fints and disabled old entry",
            tr_entry.entry_id,
            phone,
        )

    return migrated

"""Automatic migration from the legacy traderepublic Home Assistant add-on into FinTS."""

from __future__ import annotations

import logging
import os
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

LEGACY_TRADEREPUBLIC_SLUGS = (
    "605cee21_traderepublic",
    "edfe50eb_traderepublic",
    "local_traderepublic",
)


async def async_migrate_traderepublic_addon(
    hass: HomeAssistant, stop_addon: bool = True
) -> dict[str, Any]:
    """Detect legacy traderepublic add-on, fetch session status if running, and stop it."""
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    if not token:
        return {"found": False, "stopped": False}
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    session = async_get_clientsession(hass)

    for slug in LEGACY_TRADEREPUBLIC_SLUGS:
        try:
            async with session.get(
                f"http://supervisor/addons/{slug}/info",
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=8),
            ) as resp:
                if resp.status != 200:
                    continue
                payload = await resp.json()
                info = payload.get("data") or {}
                if not info.get("version"):
                    continue
                stopped = False
                if stop_addon and info.get("state") == "started":
                    async with session.post(
                        f"http://supervisor/addons/{slug}/stop",
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as stop_resp:
                        stopped = stop_resp.status == 200
                return {
                    "found": True,
                    "slug": slug,
                    "running": info.get("state") == "started",
                    "stopped": stopped,
                }
        except aiohttp.ClientError as err:
            _LOGGER.debug("Supervisor check for %s failed: %s", slug, err)
    return {"found": False, "stopped": False}

