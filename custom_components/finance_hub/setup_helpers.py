"""Setup and cleanup helpers extracted from finance_hub.__init__."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_TR_ADDON_HOST,
    CONF_TR_ADDON_PORT,
    CONF_TR_ADDON_TOKEN,
    CONF_TR_ADDON_URL,
    CONF_TR_AUTH_MODE,
    CONF_TR_DEVICE_ID,
    CONF_TR_KEEPALIVE_INTERVAL,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONF_TR_WS_KEEPALIVE,
    CONNECTION_TYPE_ENABLE_BANKING,
    DEFAULT_TR_ADDON_PORT,
    DEFAULT_TR_AUTH_MODE,
    DEFAULT_TR_KEEPALIVE_INTERVAL,
    DEFAULT_TR_WS_KEEPALIVE,
    DOMAIN,
    TR_AUTH_MODE_ADDON,
)
from .frontend import async_setup_frontend
from .hub_coordinator import FinTSPortfolioHubCoordinator
from .llm_api import async_setup_llm_api
from .services import async_setup_services
from .traderepublic_coordinator import TradeRepublicNativeCoordinator
from .traderepublic_keeper import TradeRepublicWSKeeper

_LOGGER = logging.getLogger(__name__)


def async_cleanup_legacy_entities_and_devices(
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


async def async_setup_hub_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    hub_coord: FinTSPortfolioHubCoordinator,
    update_listener: Any,
) -> bool:
    """Consolidate legacy portfolio_hub devices/entities and set up the Hub entry."""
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
    from .mcp_server import async_setup_mcp_server

    async_setup_mcp_server(hass)
    entry.async_on_unload(await async_setup_frontend(hass))
    if (unload_llm := await async_setup_llm_api(hass)) is not None:
        entry.async_on_unload(unload_llm)
    await hass.config_entries.async_forward_entry_setups(
        entry, [Platform.SENSOR, Platform.BINARY_SENSOR]
    )
    entry.async_on_unload(entry.add_update_listener(update_listener))
    return True


async def async_setup_tr_native_coordinator(
    hass: HomeAssistant, entry: ConfigEntry, domain_data: dict
) -> None:
    """Initialize Trade Republic native coordinator, keepalive keeper, and first refresh."""
    tr_coord = TradeRepublicNativeCoordinator(hass, entry)
    await tr_coord.async_load_cache()
    tr_session = str(
        entry.data.get(CONF_TR_SESSION_TOKEN) or entry.data.get("session_token") or ""
    )
    tr_refresh = str(
        entry.data.get(CONF_TR_REFRESH_TOKEN) or entry.data.get("refresh_token") or ""
    )
    tr_device_id = str(entry.data.get(CONF_TR_DEVICE_ID) or "")
    tr_addon_url = str(
        entry.options.get(CONF_TR_ADDON_URL, entry.data.get(CONF_TR_ADDON_URL, ""))
        or ""
    )
    tr_addon_token = str(
        entry.options.get(CONF_TR_ADDON_TOKEN, entry.data.get(CONF_TR_ADDON_TOKEN, ""))
        or ""
    )
    tr_keepalive_interval = int(
        entry.options.get(
            CONF_TR_KEEPALIVE_INTERVAL,
            entry.data.get(CONF_TR_KEEPALIVE_INTERVAL, DEFAULT_TR_KEEPALIVE_INTERVAL),
        )
    )
    tr_ws_keepalive = bool(
        entry.options.get(
            CONF_TR_WS_KEEPALIVE,
            entry.data.get(CONF_TR_WS_KEEPALIVE, DEFAULT_TR_WS_KEEPALIVE),
        )
    )
    tr_auth_mode = str(
        entry.options.get(
            CONF_TR_AUTH_MODE,
            entry.data.get(CONF_TR_AUTH_MODE, DEFAULT_TR_AUTH_MODE),
        )
        or DEFAULT_TR_AUTH_MODE
    )
    tr_addon_host = str(
        entry.options.get(
            CONF_TR_ADDON_HOST,
            entry.data.get(CONF_TR_ADDON_HOST, ""),
        )
        or ""
    )
    tr_addon_port = int(
        entry.options.get(
            CONF_TR_ADDON_PORT,
            entry.data.get(CONF_TR_ADDON_PORT, DEFAULT_TR_ADDON_PORT),
        )
        or DEFAULT_TR_ADDON_PORT
    )
    keeper = None
    if (
        tr_session
        or tr_refresh
        or tr_addon_url
        or tr_addon_host
        or tr_auth_mode == TR_AUTH_MODE_ADDON
    ):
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
            addon_host=tr_addon_host,
            addon_port=tr_addon_port,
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
            if entry.options.get("keep_cached_on_unavailable", True) and tr_coord.data:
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
