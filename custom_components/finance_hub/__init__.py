"""The FinTS Banking (Enhanced) integration."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_TR_ADDON_TOKEN,
    CONF_TR_ADDON_URL,
    CONF_TR_DEVICE_ID,
    CONF_TR_KEEPALIVE_INTERVAL,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONF_TR_WS_KEEPALIVE,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_TR_KEEPALIVE_INTERVAL,
    DEFAULT_TR_WS_KEEPALIVE,
    DOMAIN,
)
from .coordinator import FinTSDataUpdateCoordinator
from .frontend import async_setup_frontend
from .hub_coordinator import (
    HUB_COORDINATOR_KEY,
    HUB_ENTITIES_ADDED_KEY,
    FinTSPortfolioHubCoordinator,
)
from .llm_api import async_setup_llm_api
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
from .traderepublic_coordinator import TradeRepublicNativeCoordinator
from .traderepublic_keeper import TradeRepublicWSKeeper
from .ws_api import async_setup_ws_api

_LOGGER = logging.getLogger(__name__)
_MARKETPLACE_CHECKED_KEY = "_marketplace_checked"


_LEGACY_MARKETPLACE_REPOS = (
    "faserf/ha-traderepublic",
    "faserf/ha-trading212",
    "faserf/ha-alpaca-markets",
    "faserf/ha-finanzfluss",
    "faserf/ha-fints",
    "faserf/ha-moneymanager",
)


def _iter_marketplace_repos(repos: object) -> list[object]:
    """Return repository objects from dict or MarketplaceRepositories manager."""
    if isinstance(repos, dict):
        return list(repos.values())
    list_all = getattr(repos, "list_all", None)
    if callable(list_all):
        return list(list_all() or [])
    if isinstance(list_all, (list, tuple, set)):
        return list(list_all)
    return []


async def _async_remove_legacy_marketplace_repos(manager: object) -> bool:
    """Uninstall and remove migrated legacy repositories from HA Marketplace."""
    changed = False
    for repo_obj in _iter_marketplace_repos(getattr(manager, "repositories", None)):
        full_name = (
            getattr(getattr(repo_obj, "data", None), "full_name", "") or ""
        ).lower()
        if full_name not in _LEGACY_MARKETPLACE_REPOS:
            continue
        try:
            if getattr(getattr(repo_obj, "data", None), "installed", False):
                uninstall_fn = getattr(repo_obj, "uninstall", None)
                if callable(uninstall_fn):
                    await uninstall_fn()
                    changed = True
            remove_fn = getattr(repo_obj, "remove", None)
            if callable(remove_fn):
                remove_fn()
                changed = True
            _LOGGER.info("Removed legacy repository %s from HA Marketplace", full_name)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not remove legacy repo %s: %s", full_name, err)
    return changed


async def _async_wait_for_marketplace(hass: HomeAssistant) -> None:
    """Wait for HA startup and Marketplace/HACS manager initialization."""
    if not hass.is_running:
        started = asyncio.Event()
        hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STARTED, lambda _ev: started.set()
        )
        try:
            await asyncio.wait_for(started.wait(), timeout=180)
        except TimeoutError:
            return
    for _ in range(12):
        if _get_marketplace_managers(hass):
            return
        await asyncio.sleep(5)


def _get_marketplace_managers(hass: HomeAssistant) -> list[tuple[str, object]]:
    """Return active Marketplace/HACS manager objects from hass.data or runtime_data."""
    managers: list[tuple[str, object]] = []
    for domain in ("marketplace", "hacs"):
        if (mgr := hass.data.get(domain)) is not None:
            managers.append((domain, mgr))
        for ce in hass.config_entries.async_entries(domain):
            if (rd := getattr(ce, "runtime_data", None)) is not None:
                managers.append((domain, rd))
    return managers


async def async_ensure_marketplace_repo(
    hass: HomeAssistant, repo_full_name: str = "FaserF/ha-finance-hub"
) -> bool:
    """Ensure the repository is registered and legacy repos removed in HA Marketplace."""
    await _async_wait_for_marketplace(hass)
    registered = False
    for domain, manager in _get_marketplace_managers(hass):
        changed = await _async_remove_legacy_marketplace_repos(manager)
        domain_registered = False
        for repo_obj in _iter_marketplace_repos(getattr(manager, "repositories", None)):
            full_name = getattr(getattr(repo_obj, "data", None), "full_name", "") or ""
            if full_name.lower() == repo_full_name.lower():
                domain_registered = True
                registered = True
                break
        if not domain_registered:
            register_fn = getattr(manager, "async_register_repository", None)
            if callable(register_fn):
                try:
                    await register_fn(repo_full_name, "integration")
                    registered = True
                    changed = True
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug(
                        "Could not register %s in %s: %s",
                        repo_full_name,
                        domain,
                        err,
                    )
        if changed:
            write_fn = getattr(getattr(manager, "data", None), "async_write", None)
            if callable(write_fn):
                try:
                    await write_fn()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Could not persist %s storage: %s", domain, err)
    return registered


PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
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


def _async_cleanup_legacy_entities_and_devices(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Remove consolidated legacy entities and clear sw_version on bank/account devices."""
    ent_reg = er.async_get(hass)
    legacy_specs = [
        ("binary_sensor", f"{entry.entry_id}_tan_required"),
        ("sensor", f"{entry.entry_id}_bank_name"),
        ("sensor", f"{entry.entry_id}_active_tan"),
    ]
    if entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_ENABLE_BANKING:
        legacy_specs.extend(
            [
                ("sensor", f"{entry.entry_id}_total_holdings"),
                ("sensor", f"{entry.entry_id}_net_worth"),
            ]
        )
    for platform, unique_id in legacy_specs:
        entity_id = ent_reg.async_get_entity_id(platform, DOMAIN, unique_id)
        if entity_id:
            ent_reg.async_remove(entity_id)

    dev_reg = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        if (DOMAIN, "portfolio_hub") not in device.identifiers and device.sw_version:
            dev_reg.async_update_device(device.id, sw_version=None)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up FinTS / PSD2 Banking or standalone Wealth & Portfolio Hub."""
    domain_data = hass.data.setdefault(DOMAIN, {})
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
        # Consolidate any legacy/duplicate portfolio_hub devices & entities onto the standalone Hub entry
        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)
        hub_devices = list(
            dev_reg.async_get_devices(identifiers={(DOMAIN, "portfolio_hub")})
        )
        hub_device = next(
            (d for d in hub_devices if d.config_entry_id == entry.entry_id),
            None,
        )
        if hub_device is None and hub_devices:
            hub_device = dev_reg.async_update_device(
                hub_devices[0].id, new_config_entry_id=entry.entry_id
            )
        if hub_device is not None:
            for d in hub_devices:
                if d.id != hub_device.id:
                    dev_reg.async_remove_device(d.id)
        for ent in list(ent_reg.entities.values()):
            if (
                ent.platform == DOMAIN
                and (
                    ent.unique_id.startswith("portfolio_hub_")
                    or ent.unique_id.startswith(f"{DOMAIN}_hub_")
                )
                and (
                    ent.config_entry_id != entry.entry_id
                    or (hub_device is not None and ent.device_id != hub_device.id)
                )
            ):
                kwargs: dict[str, str] = {"config_entry_id": entry.entry_id}
                if hub_device is not None:
                    kwargs["device_id"] = hub_device.id
                ent_reg.async_update_entity(ent.entity_id, **kwargs)
        await hub_coord.async_recompute()
        await async_setup_services(hass)
        entry.async_on_unload(await async_setup_frontend(hass))
        if (unload_llm := await async_setup_llm_api(hass)) is not None:
            entry.async_on_unload(unload_llm)
        await hass.config_entries.async_forward_entry_setups(entry, [Platform.SENSOR])
        entry.async_on_unload(entry.add_update_listener(async_update_listener))
        return True

    ctype = entry.data.get(CONF_CONNECTION_TYPE)
    if ctype == CONNECTION_TYPE_TRADING212:
        t212_coord = Trading212Coordinator(hass, entry)
        await t212_coord.async_load_cache()
        try:
            await t212_coord.async_config_entry_first_refresh()
        except (ConfigEntryAuthFailed, UpdateFailed):
            if (
                entry.options.get("keep_cached_on_unavailable", True)
                and t212_coord.data
            ):
                t212_coord.data["stale"] = True
            else:
                raise
        domain_data[entry.entry_id] = t212_coord
    elif ctype == CONNECTION_TYPE_ALPACA:
        alp_coord = AlpacaCoordinator(hass, entry)
        await alp_coord.async_load_cache()
        try:
            await alp_coord.async_config_entry_first_refresh()
        except (ConfigEntryAuthFailed, UpdateFailed):
            if entry.options.get("keep_cached_on_unavailable", True) and alp_coord.data:
                alp_coord.data["stale"] = True
            else:
                raise
        domain_data[entry.entry_id] = alp_coord
    elif ctype == CONNECTION_TYPE_FINANZFLUSS:
        if "finanzfluss" not in (entry.title or "").lower():
            email = str(entry.data.get("email") or entry.title or "")
            if email:
                hass.config_entries.async_update_entry(
                    entry, title=f"Finanzfluss ({email})"
                )
        ff_coord = FinanzflussCoordinator(hass, entry)
        await ff_coord.async_load_cache()
        if ff_coord.data:
            entry.async_create_background_task(
                hass,
                ff_coord.async_refresh(),
                f"{DOMAIN}_ff_first_refresh_{entry.entry_id}",
            )
        else:
            try:
                await ff_coord.async_config_entry_first_refresh()
            except (ConfigEntryAuthFailed, UpdateFailed):
                if (
                    entry.options.get("keep_cached_on_unavailable", True)
                    and ff_coord.data
                ):
                    ff_coord.data["stale"] = True
                else:
                    raise
        domain_data[entry.entry_id] = ff_coord
    elif ctype == CONNECTION_TYPE_MONEYMANAGER:
        mm_coord = MoneyManagerCoordinator(hass, entry)
        await mm_coord.async_load_cache()
        await mm_coord.async_refresh()
        domain_data[entry.entry_id] = mm_coord
    elif ctype == CONNECTION_TYPE_TR_NATIVE:
        tr_coord = TradeRepublicNativeCoordinator(hass, entry)
        await tr_coord.async_load_cache()
        tr_session = str(
            entry.data.get(CONF_TR_SESSION_TOKEN)
            or entry.data.get("session_token")
            or ""
        )
        tr_refresh = str(
            entry.data.get(CONF_TR_REFRESH_TOKEN)
            or entry.data.get("refresh_token")
            or ""
        )
        tr_device_id = str(entry.data.get(CONF_TR_DEVICE_ID) or "")
        tr_addon_url = str(
            entry.options.get(CONF_TR_ADDON_URL, entry.data.get(CONF_TR_ADDON_URL, ""))
            or ""
        )
        tr_addon_token = str(
            entry.options.get(
                CONF_TR_ADDON_TOKEN, entry.data.get(CONF_TR_ADDON_TOKEN, "")
            )
            or ""
        )
        tr_keepalive_interval = int(
            entry.options.get(
                CONF_TR_KEEPALIVE_INTERVAL,
                entry.data.get(
                    CONF_TR_KEEPALIVE_INTERVAL, DEFAULT_TR_KEEPALIVE_INTERVAL
                ),
            )
        )
        tr_ws_keepalive = bool(
            entry.options.get(
                CONF_TR_WS_KEEPALIVE,
                entry.data.get(CONF_TR_WS_KEEPALIVE, DEFAULT_TR_WS_KEEPALIVE),
            )
        )
        keeper = None
        if tr_session or tr_refresh or tr_addon_url:
            keeper = TradeRepublicWSKeeper(
                hass,
                str(entry.data.get(CONF_TR_PHONE_NUMBER, "")),
                str(entry.data.get("pin", "")),
                tr_session,
                entry=entry,
                refresh_token=tr_refresh,
                device_id=tr_device_id,
                interval_seconds=tr_keepalive_interval,
                ws_keepalive=tr_ws_keepalive,
                addon_url=tr_addon_url,
                addon_token=tr_addon_token,
            )
            await keeper.async_load_tokens()
            domain_data[f"{entry.entry_id}_tr_keeper"] = keeper
            entry.async_on_unload(keeper.async_stop)
        if tr_coord.data:
            entry.async_create_background_task(
                hass,
                tr_coord.async_refresh(),
                f"{DOMAIN}_tr_first_refresh_{entry.entry_id}",
            )
        else:
            try:
                await tr_coord.async_config_entry_first_refresh()
            except (ConfigEntryAuthFailed, UpdateFailed) as err:
                if (
                    entry.options.get("keep_cached_on_unavailable", True)
                    and tr_coord.data
                ):
                    _LOGGER.warning(
                        "Trade Republic initial refresh failed (%s); keeping cached portfolio data",
                        err,
                    )
                    tr_coord.data["stale"] = True
                    if isinstance(err, ConfigEntryAuthFailed):
                        entry.async_start_reauth(hass)
                else:
                    raise
        domain_data[entry.entry_id] = tr_coord
        if keeper is not None:
            keeper.start()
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

    # Ensure standalone Wealth & Portfolio Hub entry exists once across all banks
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
    entry.async_on_unload(await async_setup_frontend(hass))
    if (unload_llm := await async_setup_llm_api(hass)) is not None:
        entry.async_on_unload(unload_llm)
    _async_cleanup_legacy_entities_and_devices(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _async_refresh_external_brokers(_event_or_now: Event | object) -> None:
        await hub_coord.async_recompute()

    if hass.is_running:
        entry.async_on_unload(
            async_call_later(hass, 30, _async_refresh_external_brokers)
        )
    else:
        fired = False

        async def _on_started(event: Event) -> None:
            nonlocal fired
            fired = True
            await _async_refresh_external_brokers(event)

        unsub = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_started)

        def _cleanup_started_listener() -> None:
            if not fired:
                unsub()

        entry.async_on_unload(_cleanup_started_listener)

    entry.async_on_unload(entry.add_update_listener(async_update_listener))

    # Optional FaserF ecosystem + native HA Sentinel registration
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
        [Platform.SENSOR]
        if entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB
        else PLATFORMS
    )
    unload_ok = await hass.config_entries.async_unload_platforms(entry, platforms)
    if unload_ok:
        domain_data.pop(entry.entry_id, None)
        domain_data.pop(f"{entry.entry_id}_tr_keeper", None)
        remaining_banks = [k for k in domain_data if not k.startswith("_")]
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


async def async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options or config entry updates (skip background TR token rotations)."""
    ignore_set = hass.data.get(DOMAIN, {}).get("_ignore_next_reload")
    if isinstance(ignore_set, set) and entry.entry_id in ignore_set:
        ignore_set.discard(entry.entry_id)
        return
    await hass.config_entries.async_reload(entry.entry_id)
