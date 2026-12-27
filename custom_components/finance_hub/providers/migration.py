"""Unified auto-migration from legacy standalone finance integrations into finance_hub."""

from __future__ import annotations

import logging
import os
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import storage
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import (
    CONF_CONNECTION_TYPE,
    CONF_MIGRATED_FROM,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_FINTS,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from . import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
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
        str(e.data.get(CONF_MIGRATED_FROM) or "")
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.data.get(CONF_MIGRATED_FROM)
    }

    migrated = 0
    legacy_domains = (
        "fints",
        "traderepublic",
        "trading212",
        "alpaca_markets",
        "finanzfluss",
        "moneymanager",
    )
    for leg_domain in legacy_domains:
        if leg_domain == DOMAIN:
            continue
        for old in list(hass.config_entries.async_entries(leg_domain)):
            if old.entry_id in existing_legacy_ids:
                await hass.config_entries.async_remove(old.entry_id)
                ir.async_delete_issue(
                    hass, DOMAIN, f"migrated_{leg_domain}_{old.entry_id}"
                )
                continue
            if old.disabled_by is not None:
                # If already migrated by unique_id (e.g. tr_<phone>), remove stale disabled entry
                phone = str(
                    old.data.get(CONF_TR_PHONE_NUMBER)
                    or old.data.get("phone_number")
                    or ""
                ).strip()
                stale_uid = (
                    f"tr_{phone}"
                    if leg_domain == "traderepublic" and phone
                    else (old.unique_id or f"{leg_domain}_{old.entry_id}")
                )
                if stale_uid in existing_uids or (
                    leg_domain == "fints"
                    and old.data.get(CONF_CONNECTION_TYPE) == "hub"
                ):
                    await hass.config_entries.async_remove(old.entry_id)
                    ir.async_delete_issue(
                        hass, DOMAIN, f"migrated_{leg_domain}_{old.entry_id}"
                    )
                continue

            new_data: dict[str, Any] = {
                k: v
                for k, v in old.data.items()
                if not str(k).startswith("REDACTED_SECRET_")
            }
            new_data[CONF_MIGRATED_FROM] = old.entry_id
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
                email = str(old.data.get("email") or old.entry_id).strip()
                uid = f"finanzfluss_{email.lower()}"
                if "finanzfluss" not in title.lower():
                    title = f"Finanzfluss ({email})"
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
                    await hass.config_entries.async_remove(old.entry_id)
                    continue
                if not new_data.get(CONF_CONNECTION_TYPE):
                    new_data[CONF_CONNECTION_TYPE] = CONNECTION_TYPE_FINTS
                uid = old.unique_id or f"fints_{old.entry_id}"
            elif leg_domain == "moneymanager":
                new_data[CONF_CONNECTION_TYPE] = CONNECTION_TYPE_MONEYMANAGER
                host = str(old.data.get("host") or "127.0.0.1").strip()
                port = int(old.data.get("port") or 8888)
                uid = f"moneymanager_{host}_{port}"

            if uid in existing_uids:
                await hass.config_entries.async_remove(old.entry_id)
                ir.async_delete_issue(
                    hass, DOMAIN, f"migrated_{leg_domain}_{old.entry_id}"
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
            await hass.config_entries.async_remove(old.entry_id)
            ir.async_delete_issue(hass, DOMAIN, f"migrated_{leg_domain}_{old.entry_id}")
            existing_uids.add(uid)
            migrated += 1
            _LOGGER.info(
                "Migrated and removed %s entry %s (%s) into %s",
                leg_domain,
                old.entry_id,
                title,
                DOMAIN,
            )

    _cleanup_legacy_repairs(hass)
    # NOTE: Auto-uninstall of legacy addons is disabled - companion add-on must remain optional
    # await _async_uninstall_legacy_addons(hass)
    return migrated


_LEGACY_TRADEREPUBLIC_ADDONS = (
    "605cee21_traderepublic",
    "edfe50eb_traderepublic",
    "local_traderepublic",
)


async def _async_uninstall_legacy_addons(hass: HomeAssistant) -> None:
    """Stop and uninstall deprecated traderepublic add-ons via Supervisor API."""
    token = os.environ.get("SUPERVISOR_TOKEN") or os.environ.get("HASSIO_TOKEN") or ""
    if not token:
        return
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    session = async_get_clientsession(hass)
    for slug in _LEGACY_TRADEREPUBLIC_ADDONS:
        try:
            async with session.get(
                f"http://supervisor/addons/{slug}/info",
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=8),
            ) as resp:
                if resp.status != 200:
                    continue
                info = (await resp.json()).get("data") or {}
                if not info.get("version"):
                    continue
                if info.get("state") == "started":
                    await session.post(
                        f"http://supervisor/addons/{slug}/stop",
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=15),
                    )
                async with session.post(
                    f"http://supervisor/addons/{slug}/uninstall",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as uninst_resp:
                    if uninst_resp.status == 200:
                        _LOGGER.info(
                            "Uninstalled legacy add-on %s after migration", slug
                        )
                    else:
                        _LOGGER.warning(
                            "Supervisor failed to uninstall %s (HTTP %s)",
                            slug,
                            uninst_resp.status,
                        )
        except aiohttp.ClientError as err:
            _LOGGER.debug("Supervisor uninstall check for %s failed: %s", slug, err)


def _cleanup_legacy_repairs(hass: HomeAssistant) -> None:
    """Remove obsolete standalone migration repairs and upgrade unfixable notices."""
    reg = ir.async_get(hass)
    if reg is None:
        return
    for (issue_domain, issue_id), issue in list(reg.issues.items()):
        if issue_domain == "fints" and issue_id.startswith("tr_migrated_to_fints_"):
            ir.async_delete_issue(hass, issue_domain, issue_id)
        elif issue_domain == "traderepublic" and issue_id.startswith(
            "addon_migrated_to_native_"
        ):
            ir.async_delete_issue(hass, issue_domain, issue_id)
        elif issue_domain == DOMAIN and issue_id.startswith("migrated_"):
            placeholders = dict(issue.translation_placeholders or {})
            needs_upgrade = (
                not issue.is_fixable
                or not placeholders.get("legacy_domain")
                or not placeholders.get("source")
                or not placeholders.get("entry_id")
            )
            if not needs_upgrade:
                continue
            legacy_entry_id = issue_id.split("_")[-1] if "_" in issue_id else ""
            old_entry = (
                hass.config_entries.async_get_entry(legacy_entry_id)
                if legacy_entry_id
                else None
            )
            if old_entry is None:
                ir.async_delete_issue(hass, DOMAIN, issue_id)
            else:
                source_title = old_entry.title or old_entry.domain
                ir.async_create_issue(
                    hass,
                    DOMAIN,
                    issue_id,
                    is_fixable=True,
                    is_persistent=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="legacy_migrated",
                    translation_placeholders={
                        "source": source_title,
                        "legacy_domain": old_entry.domain,
                        "entry_id": old_entry.entry_id,
                    },
                    data={
                        "entry_id": old_entry.entry_id,
                        "legacy_domain": old_entry.domain,
                        "source": source_title,
                    },
                )
