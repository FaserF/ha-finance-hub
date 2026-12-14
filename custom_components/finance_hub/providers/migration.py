"""Unified auto-migration from legacy standalone finance integrations into finance_hub."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import storage

from ..const import (
    CONF_CONNECTION_TYPE,
    CONF_TR_MIGRATED_FROM,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from . import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_TRADING212,
)

_LOGGER = logging.getLogger(__name__)
_MIGRATED_FLAG = "_legacy_finance_migrated"


async def async_migrate_legacy_integrations(hass: HomeAssistant) -> int:
    """Import active fints, traderepublic, trading212, alpaca_markets & finanzfluss entries."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get(_MIGRATED_FLAG):
        return 0
    domain_data[_MIGRATED_FLAG] = True

    existing_uids = {
        e.unique_id for e in hass.config_entries.async_entries(DOMAIN) if e.unique_id
    }
    existing_legacy_ids = {
        str(e.data.get(CONF_TR_MIGRATED_FROM) or "")
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.data.get(CONF_TR_MIGRATED_FROM)
    }

    migrated = 0
    legacy_domains = (
        "fints",
        "traderepublic",
        "trading212",
        "alpaca_markets",
        "finanzfluss",
    )
    for leg_domain in legacy_domains:
        if leg_domain == DOMAIN:
            continue
        for old in hass.config_entries.async_entries(leg_domain):
            if old.disabled_by is not None or old.entry_id in existing_legacy_ids:
                continue

            new_data: dict[str, Any] = {**old.data, CONF_TR_MIGRATED_FROM: old.entry_id}
            uid = old.unique_id or f"{leg_domain}_{old.entry_id}"
            title = old.title or leg_domain

            if leg_domain == "traderepublic":
                phone = str(
                    old.data.get(CONF_TR_PHONE_NUMBER)
                    or old.data.get("phone_number")
                    or ""
                ).strip()
                if not phone:
                    continue
                uid = f"tr_{phone}"
                new_data[CONF_CONNECTION_TYPE] = CONNECTION_TYPE_TR_NATIVE
                new_data[CONF_TR_PHONE_NUMBER] = phone
                tok_store: storage.Store[dict[str, Any]] = storage.Store(
                    hass, 1, f"traderepublic_tokens_{old.entry_id}"
                )
                saved = await tok_store.async_load()
                if isinstance(saved, dict):
                    if saved.get(CONF_TR_REFRESH_TOKEN):
                        new_data[CONF_TR_REFRESH_TOKEN] = saved[CONF_TR_REFRESH_TOKEN]
                    if saved.get(CONF_TR_SESSION_TOKEN):
                        new_data[CONF_TR_SESSION_TOKEN] = saved[CONF_TR_SESSION_TOKEN]
            elif leg_domain == "trading212":
                new_data[CONF_CONNECTION_TYPE] = CONNECTION_TYPE_TRADING212
                uid = f"t212_{old.unique_id or old.entry_id}"
            elif leg_domain == "alpaca_markets":
                new_data[CONF_CONNECTION_TYPE] = CONNECTION_TYPE_ALPACA
                uid = f"alpaca_{old.unique_id or old.entry_id}"
            elif leg_domain == "finanzfluss":
                new_data[CONF_CONNECTION_TYPE] = CONNECTION_TYPE_FINANZFLUSS
                uid = (
                    f"finanzfluss_{str(old.data.get('email') or old.entry_id).lower()}"
                )
                ff_store: storage.Store[dict[str, Any]] = storage.Store(
                    hass, 1, f"finanzfluss_tokens_{old.entry_id}"
                )
                ff_saved = await ff_store.async_load()
                if isinstance(ff_saved, dict):
                    for k in ("ff_access_token", "wapi_access_token", "refresh_token"):
                        if ff_saved.get(k):
                            new_data[k] = ff_saved[k]
            elif leg_domain == "fints":
                if old.data.get(CONF_CONNECTION_TYPE) == "hub" and any(
                    e.data.get(CONF_CONNECTION_TYPE) == "hub"
                    for e in hass.config_entries.async_entries(DOMAIN)
                ):
                    await hass.config_entries.async_set_disabled_by(
                        old.entry_id, ConfigEntryDisabler.USER
                    )
                    continue
                uid = old.unique_id or f"fints_{old.entry_id}"

            if uid in existing_uids:
                await hass.config_entries.async_set_disabled_by(
                    old.entry_id, ConfigEntryDisabler.USER
                )
                continue

            await hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": "import"},
                data={
                    "__migrated_uid": uid,
                    "__migrated_title": title,
                    "__migrated_options": dict(old.options or {}),
                    **new_data,
                },
            )
            await hass.config_entries.async_set_disabled_by(
                old.entry_id, ConfigEntryDisabler.USER
            )
            ir.async_create_issue(
                hass,
                DOMAIN,
                f"migrated_{leg_domain}_{old.entry_id}",
                is_fixable=False,
                is_persistent=True,
                severity=ir.IssueSeverity.WARNING,
                translation_key="legacy_migrated",
                translation_placeholders={"source": title},
            )
            existing_uids.add(uid)
            migrated += 1
            _LOGGER.info(
                "Migrated %s entry %s (%s) into %s",
                leg_domain,
                old.entry_id,
                title,
                DOMAIN,
            )

    return migrated
