"""Home Assistant Marketplace / HACS registration and legacy repo cleanup."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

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
