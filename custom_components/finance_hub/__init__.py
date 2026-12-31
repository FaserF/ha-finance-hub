"""The FinTS Banking (Enhanced) integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import (
    EVENT_HOMEASSISTANT_STARTED,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_TR_PHONE_NUMBER,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
)
from .coordinator import FinTSDataUpdateCoordinator
from .frontend import async_setup_frontend
from .helpers import sanitize_connection_title
from .hub_coordinator import (
    HUB_COORDINATOR_KEY,
    HUB_ENTITIES_ADDED_KEY,
    FinTSPortfolioHubCoordinator,
)
from .llm_api import async_setup_llm_api
from .marketplace_setup import (
    _LEGACY_MARKETPLACE_REPOS,
    _async_remove_legacy_marketplace_repos,
    _async_wait_for_marketplace,
    _get_marketplace_managers,
    _iter_marketplace_repos,
    async_ensure_marketplace_repo,
)
from .pii_migration import async_sanitize_entry_and_registry
from .providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)
from .providers.alpaca import AlpacaCoordinator
from .providers.finanzfluss import FinanzflussCoordinator
from .providers.migration import async_migrate_legacy_integrations
from .providers.moneymanager import MoneyManagerCoordinator
from .providers.trading212 import Trading212Coordinator
from .services import async_setup_services, async_unload_services
from .setup_helpers import (
    async_cleanup_legacy_entities_and_devices as _async_cleanup_legacy_entities_and_devices,
)
from .setup_helpers import (
    async_setup_hub_entry,
    async_setup_tr_native_coordinator,
)
from .ws_api import async_setup_ws_api

_LOGGER = logging.getLogger(__name__)
_MARKETPLACE_CHECKED_KEY = "_marketplace_checked"

__all__ = [
    "PLATFORMS",
    "_LEGACY_MARKETPLACE_REPOS",
    "_async_remove_legacy_marketplace_repos",
    "_async_wait_for_marketplace",
    "_get_marketplace_managers",
    "_iter_marketplace_repos",
    "async_ensure_marketplace_repo",
    "async_remove_entry",
    "async_setup",
    "async_setup_entry",
    "async_unload_entry",
    "async_update_listener",
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.UPDATE,
]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_setup_ws_api(hass)
    """Set up the FinTS component from YAML if configured."""
    if DOMAIN in config:
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_IMPORT},
                data=dict(config[DOMAIN]),
            )
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up FinTS / PSD2 Banking or standalone Wealth & Portfolio Hub."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    ir.async_delete_issue(hass, DOMAIN, f"restart_required_{DOMAIN}")
    _ctype = str(entry.data.get(CONF_CONNECTION_TYPE) or "")
    _clean_title = sanitize_connection_title(
        entry.title or _ctype or "Finance Hub", _ctype
    )
    await async_sanitize_entry_and_registry(hass, entry, _clean_title)
    if HUB_COORDINATOR_KEY not in domain_data:
        domain_data[HUB_COORDINATOR_KEY] = FinTSPortfolioHubCoordinator(hass)
    hub_coord: FinTSPortfolioHubCoordinator = domain_data[HUB_COORDINATOR_KEY]

    entry.async_create_background_task(
        hass, async_migrate_legacy_integrations(hass), f"{DOMAIN}_legacy_migration"
    )
    if not domain_data.get(_MARKETPLACE_CHECKED_KEY):
        domain_data[_MARKETPLACE_CHECKED_KEY] = True
        entry.async_create_background_task(
            hass, async_ensure_marketplace_repo(hass), f"{DOMAIN}_marketplace_check"
        )

    if entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB:
        return await async_setup_hub_entry(
            hass, entry, hub_coord, async_update_listener
        )

    ctype = entry.data.get(CONF_CONNECTION_TYPE)
    if ctype == CONNECTION_TYPE_TRADING212:
        t212_coord = Trading212Coordinator(hass, entry)
        await t212_coord.async_load_cache()
        entry.async_create_background_task(
            hass,
            t212_coord.async_refresh(),
            f"{DOMAIN}_t212_deferred_{entry.entry_id}",
        )
        domain_data[entry.entry_id] = t212_coord
    elif ctype == CONNECTION_TYPE_ALPACA:
        alp_coord = AlpacaCoordinator(hass, entry)
        await alp_coord.async_load_cache()
        entry.async_create_background_task(
            hass,
            alp_coord.async_refresh(),
            f"{DOMAIN}_alp_deferred_{entry.entry_id}",
        )
        domain_data[entry.entry_id] = alp_coord
    elif ctype == CONNECTION_TYPE_FINANZFLUSS:
        if "finanzfluss" not in (entry.title or "").lower():
            hass.config_entries.async_update_entry(entry, title="Finanzfluss")
        ff_coord = FinanzflussCoordinator(hass, entry)
        await ff_coord.async_load_cache()
        entry.async_create_background_task(
            hass,
            ff_coord.async_refresh(),
            f"{DOMAIN}_ff_first_refresh_{entry.entry_id}",
        )
        domain_data[entry.entry_id] = ff_coord
    elif ctype == CONNECTION_TYPE_MONEYMANAGER:
        mm_coord = MoneyManagerCoordinator(hass, entry)
        await mm_coord.async_load_cache()
        entry.async_create_background_task(
            hass,
            mm_coord.async_refresh(),
            f"{DOMAIN}_mm_deferred_{entry.entry_id}",
        )
        domain_data[entry.entry_id] = mm_coord
    elif ctype == CONNECTION_TYPE_TR_NATIVE:
        await async_setup_tr_native_coordinator(hass, entry, domain_data)
    else:
        coordinator = FinTSDataUpdateCoordinator(hass, entry)
        if not await coordinator.async_try_load_psd2_cache():
            if entry.options.get("keep_cached_on_unavailable", True):
                entry.async_create_background_task(
                    hass,
                    coordinator.async_refresh(),
                    f"{DOMAIN}_fints_first_refresh_{entry.entry_id}",
                )
            else:
                try:
                    await coordinator.async_config_entry_first_refresh()
                except (ConfigEntryAuthFailed, UpdateFailed) as err:
                    if coordinator.data:
                        _LOGGER.warning(
                            "Bank initial refresh failed (%s); keeping cached data", err
                        )
                        coordinator.data["stale"] = True
                    else:
                        raise
        domain_data[entry.entry_id] = coordinator

    entry.async_create_background_task(
        hass, hub_coord.async_recompute(), f"{DOMAIN}_hub_recompute_{entry.entry_id}"
    )

    if not any(
        e.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB
        for e in hass.config_entries.async_entries(DOMAIN)
    ):
        entry.async_create_background_task(
            hass,
            hass.config_entries.flow.async_init(
                DOMAIN, context={"source": "hub"}, data={}
            ),
            f"{DOMAIN}_init_hub",
        )

    await async_setup_services(hass)
    from .mcp_server import async_setup_mcp_server

    async_setup_mcp_server(hass)
    entry.async_on_unload(await async_setup_frontend(hass))
    if (unload_llm := await async_setup_llm_api(hass)) is not None:
        entry.async_on_unload(unload_llm)
    _async_cleanup_legacy_entities_and_devices(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _async_refresh_external_brokers(_event_or_now: Event | object) -> None:
        if hass.is_stopping:
            return
        await hub_coord.async_recompute()

    if hass.is_running:
        entry.async_on_unload(
            async_call_later(hass, 30, _async_refresh_external_brokers)
        )
    elif "_started_unsub" not in domain_data:
        started_fired = False

        async def _on_started(event: Event) -> None:
            nonlocal started_fired
            started_fired = True
            domain_data.pop("_started_unsub", None)
            if hass.is_stopping:
                return
            task = hass.async_create_task(_async_refresh_external_brokers(event))
            domain_data["_started_task"] = task

        domain_data["_started_unsub"] = hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STARTED, _on_started
        )

        def _on_stop(_event: Event) -> None:
            domain_data.pop("_stop_unsub", None)
            unsub_s = domain_data.pop("_started_unsub", None)
            if callable(unsub_s) and not started_fired:
                unsub_s()
            started_task = domain_data.pop("_started_task", None)
            if started_task is not None and not started_task.done():
                started_task.cancel()
            hub_coord.cancel_background_tasks()

        if "_stop_unsub" not in domain_data:
            domain_data["_stop_unsub"] = hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STOP, _on_stop
            )
    elif "_stop_unsub" not in domain_data:

        def _on_stop_only(_event: Event) -> None:
            domain_data.pop("_stop_unsub", None)
            hub_coord.cancel_background_tasks()

        domain_data["_stop_unsub"] = hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, _on_stop_only
        )

    entry.async_on_unload(entry.add_update_listener(async_update_listener))

    try:
        from faserf_ha_templates.ecosystem import async_register_faserf_integration

        entry.async_create_background_task(
            hass,
            async_register_faserf_integration(
                hass,
                entry,
                capabilities={"receipts_consumer", "finance_hub"},
            ),
            f"{DOMAIN}_ecosystem_{entry.entry_id}",
        )
    except ImportError:
        _LOGGER.debug("faserf_ha_templates.ecosystem not installed; skipping hook")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a FinTS config entry."""
    domain_data = hass.data.get(DOMAIN, {})
    keeper = domain_data.get(f"{entry.entry_id}_tr_keeper")
    if keeper is not None and getattr(keeper, "refresh_token", ""):
        try:
            await keeper.async_rotate_now(force=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Pre-unload TR rotation skipped: %s", err)
    platforms = (
        [Platform.SENSOR, Platform.BINARY_SENSOR]
        if entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB
        else PLATFORMS
    )
    unload_ok = await hass.config_entries.async_unload_platforms(entry, platforms)
    if unload_ok:
        domain_data.pop(entry.entry_id, None)
        domain_data.pop(f"{entry.entry_id}_tr_keeper", None)
        from .providers.yahoo_watchlist import YAHOO_WATCHLIST_KEY

        remaining_banks = [
            k
            for k in domain_data
            if not k.startswith("_") and k != YAHOO_WATCHLIST_KEY
        ]
        if not remaining_banks:
            domain_data.pop(HUB_COORDINATOR_KEY, None)
            domain_data.pop(HUB_ENTITIES_ADDED_KEY, None)
        else:
            hub_coord = domain_data.get(HUB_COORDINATOR_KEY)
            if hub_coord is not None:
                await hub_coord.async_recompute()
        await async_unload_services(hass)
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clean up cached provider data when an entry is removed (unless configured to keep)."""
    if entry.options.get("keep_cache_on_remove", False):
        return
    phone = str(entry.data.get(CONF_TR_PHONE_NUMBER) or "").replace("+", "")
    keys = [
        f"{DOMAIN}.delta.{entry.entry_id}",
        f"{DOMAIN}_tr_tokens_{entry.entry_id}",
        f"{DOMAIN}.psd2_cache.{entry.entry_id}",
        f"{DOMAIN}_ff_tokens_{entry.entry_id}",
        f"{DOMAIN}_ff_cache_{entry.entry_id}",
        f"{DOMAIN}_t212_cache_{entry.entry_id}",
        f"{DOMAIN}_alpaca_cache_{entry.entry_id}",
        f"finance_hub_mm_{entry.entry_id}",
    ]
    if phone:
        keys.append(f"{DOMAIN}_tr_{phone}")
    from .mariadb_kv import HubStore

    for key in keys:
        try:
            await HubStore(hass, 1, key).async_remove()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed to remove cache store %s: %s", key, err)

    hub_coord = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
    if hub_coord is not None and hasattr(hub_coord, "history_store"):
        lkg = hub_coord.history_store.data.get("provider_lkg_cache")
        if isinstance(lkg, dict):
            removed_key = entry.entry_id
            changed = lkg.pop(removed_key, None) is not None
            ctype = str(entry.data.get(CONF_CONNECTION_TYPE) or "")
            if ctype and isinstance(lkg.get("external_brokers"), dict):
                brokers_map = lkg["external_brokers"]
                for bk in list(brokers_map.keys()):
                    if bk == removed_key or (
                        isinstance(brokers_map[bk], dict)
                        and brokers_map[bk].get("entry_id") == removed_key
                    ):
                        brokers_map.pop(bk, None)
                        changed = True
            if changed:
                await hub_coord.history_store.async_save()


async def async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options or config entry updates (skip background TR token rotations)."""
    ignore_set = hass.data.get(DOMAIN, {}).get("_ignore_next_reload")
    if isinstance(ignore_set, set) and entry.entry_id in ignore_set:
        ignore_set.discard(entry.entry_id)
        return
    await hass.config_entries.async_reload(entry.entry_id)
