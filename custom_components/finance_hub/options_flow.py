"""Config flow and Options flow for FinTS Banking."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import voluptuous as vol
from faserf_ha_templates.config_flow_base import BaseOptionsFlow
from homeassistant import config_entries
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_DESTATIS_API_TOKEN,
    CONF_FETCH_TRANSACTIONS,
    CONF_INCLUDE_PAPER_TRADING,
    CONF_INFLATION_MODE,
    CONF_INFLATION_RATE,
    CONF_MARIADB_PASSWORD,
    CONF_PRODUCT_ID,
    CONF_SCAN_INTERVAL,
    CONF_TAN_MEDIUM,
    CONF_TR_ADDON_HOST,
    CONF_TR_ADDON_PORT,
    CONF_TR_ADDON_TOKEN,
    CONF_TR_ADDON_URL,
    CONF_TR_AUTH_MODE,
    CONF_TR_KEEPALIVE_INTERVAL,
    CONF_TR_WS_KEEPALIVE,
    CONF_TRANSACTION_DAYS,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_FETCH_TRANSACTIONS,
    DEFAULT_INCLUDE_PAPER_TRADING,
    DEFAULT_INFLATION_MODE,
    DEFAULT_PRODUCT_ID,
    DEFAULT_PSD2_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TR_ADDON_PORT,
    DEFAULT_TR_AUTH_MODE,
    DEFAULT_TR_KEEPALIVE_INTERVAL,
    DEFAULT_TR_SCAN_INTERVAL,
    DEFAULT_TR_WS_KEEPALIVE,
    DEFAULT_TRANSACTION_DAYS,
    DOMAIN,
    MAX_TR_KEEPALIVE_INTERVAL,
    MIN_PSD2_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    MIN_TR_KEEPALIVE_INTERVAL,
    MIN_TR_SCAN_INTERVAL,
    TR_AUTH_MODE_ADDON,
    TR_AUTH_MODE_MANUAL,
    TR_AUTH_MODE_NATIVE,
)
from .hub_coordinator import (
    ECB_DE_HICP_URL,
    HUB_COORDINATOR_KEY,
    async_fetch_ecb_rate,
)
from .options_flow_schemas import build_hub_options_schema

_LOGGER = logging.getLogger(__name__)


class FinTSOptionsFlowHandler(BaseOptionsFlow):
    """Handle options for FinTS Banking."""

    # __init__.py registers entry.add_update_listener (to skip background TR token reloads);
    # HA 2026.12 forbids combining update listeners with OptionsFlowWithReload.automatic_reload=True.
    automatic_reload = False

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize options flow."""
        super().__init__()
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Manage the FinTS options."""
        hub_coord = self.hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if user_input is not None:
            updated = dict(user_input)
            for secret_key in (
                CONF_MARIADB_PASSWORD,
                CONF_DESTATIS_API_TOKEN,
                CONF_TR_ADDON_TOKEN,
                "mcp_api_token",
            ):
                if not updated.get(secret_key):
                    existing_val = self._config_entry.options.get(secret_key, "")
                    if existing_val:
                        updated[secret_key] = existing_val
            try:
                from faserf_ha_templates.mcp_server_base import (
                    ensure_ha_mcp_token,  # type: ignore[import-not-found]
                )
            except ImportError:
                from .mcp_server_base import ensure_ha_mcp_token
            ensure_ha_mcp_token(updated)
            if updated.get(CONF_INFLATION_MODE, DEFAULT_INFLATION_MODE) == "auto":
                cached_inf = (
                    hub_coord.history_store.data.get("inflation_cache")
                    if hub_coord is not None
                    else None
                )
                if not (isinstance(cached_inf, dict) and "rate" in cached_inf):
                    live_rate = await async_fetch_ecb_rate(self.hass, ECB_DE_HICP_URL)
                    if live_rate is not None:
                        updated[CONF_INFLATION_RATE] = live_rate
                        if hub_coord is not None:
                            hub_coord.history_store.data["inflation_cache"] = {
                                "rate": live_rate,
                                "fetched_at": datetime.now(UTC).isoformat(),
                                "source": "ECB (DE HICP)",
                            }
                            await hub_coord.history_store.async_save()
            return self.async_create_entry(title="", data=updated)

        is_psd2 = (
            self._config_entry.data.get(CONF_CONNECTION_TYPE)
            == CONNECTION_TYPE_ENABLE_BANKING
        )
        is_tr_native = (
            self._config_entry.data.get(CONF_CONNECTION_TYPE)
            == CONNECTION_TYPE_TR_NATIVE
        )
        default_interval = (
            DEFAULT_TR_SCAN_INTERVAL
            if is_tr_native
            else (DEFAULT_PSD2_SCAN_INTERVAL if is_psd2 else DEFAULT_SCAN_INTERVAL)
        )
        min_interval = (
            MIN_TR_SCAN_INTERVAL
            if is_tr_native
            else (MIN_PSD2_SCAN_INTERVAL if is_psd2 else MIN_SCAN_INTERVAL)
        )
        opts = self._config_entry.options
        conn_type = str(self._config_entry.data.get(CONF_CONNECTION_TYPE) or "fints")
        schema_dict: dict[Any, Any] = {}

        if conn_type != "hub":
            current_interval = opts.get(
                CONF_SCAN_INTERVAL,
                self._config_entry.data.get(CONF_SCAN_INTERVAL, default_interval),
            )
            current_product_id = opts.get(
                CONF_PRODUCT_ID,
                self._config_entry.data.get(CONF_PRODUCT_ID, DEFAULT_PRODUCT_ID),
            )
            current_tan_medium = opts.get(
                CONF_TAN_MEDIUM,
                self._config_entry.data.get(CONF_TAN_MEDIUM, ""),
            )
            current_days = opts.get(
                CONF_TRANSACTION_DAYS,
                self._config_entry.data.get(
                    CONF_TRANSACTION_DAYS, DEFAULT_TRANSACTION_DAYS
                ),
            )
            schema_dict[
                vol.Optional(
                    CONF_SCAN_INTERVAL, default=max(current_interval, min_interval)
                )
            ] = vol.All(vol.Coerce(int), vol.Range(min=min_interval))
            if conn_type in ("fints", CONNECTION_TYPE_ENABLE_BANKING):
                schema_dict[
                    vol.Optional(CONF_TRANSACTION_DAYS, default=max(current_days, 1))
                ] = vol.All(vol.Coerce(int), vol.Range(min=1, max=365))
                schema_dict[
                    vol.Optional(
                        CONF_FETCH_TRANSACTIONS,
                        default=opts.get(
                            CONF_FETCH_TRANSACTIONS, DEFAULT_FETCH_TRANSACTIONS
                        ),
                    )
                ] = bool
            if conn_type == "fints":
                schema_dict[
                    vol.Optional(CONF_PRODUCT_ID, default=current_product_id)
                ] = str
                schema_dict[
                    vol.Optional(CONF_TAN_MEDIUM, default=current_tan_medium)
                ] = str
            if is_tr_native:
                schema_dict[
                    vol.Optional(
                        CONF_TR_AUTH_MODE,
                        default=str(
                            opts.get(
                                CONF_TR_AUTH_MODE,
                                self._config_entry.data.get(
                                    CONF_TR_AUTH_MODE, DEFAULT_TR_AUTH_MODE
                                ),
                            )
                        ),
                    )
                ] = SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(
                                value=TR_AUTH_MODE_ADDON,
                                label="Companion Add-on (Recommended — 24/7 Keeper & QR Login)",
                            ),
                            SelectOptionDict(
                                value=TR_AUTH_MODE_NATIVE,
                                label="Direct REST / App-Push (Fallback — may expire with HTTP 401)",
                            ),
                            SelectOptionDict(
                                value=TR_AUTH_MODE_MANUAL,
                                label="Manual tr_session Cookie (Short-lived fallback)",
                            ),
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                )
                from .traderepublic_addon import suggest_default_addon_host

                cfg_host = str(
                    opts.get(
                        CONF_TR_ADDON_HOST,
                        self._config_entry.data.get(CONF_TR_ADDON_HOST, ""),
                    )
                    or ""
                ).strip()
                schema_dict[
                    vol.Optional(
                        CONF_TR_ADDON_HOST,
                        default=cfg_host or suggest_default_addon_host(),
                    )
                ] = str
                schema_dict[
                    vol.Optional(
                        CONF_TR_ADDON_PORT,
                        default=int(
                            opts.get(
                                CONF_TR_ADDON_PORT,
                                self._config_entry.data.get(
                                    CONF_TR_ADDON_PORT, DEFAULT_TR_ADDON_PORT
                                ),
                            )
                        ),
                    )
                ] = vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))
                schema_dict[
                    vol.Optional(
                        CONF_TR_KEEPALIVE_INTERVAL,
                        default=int(
                            opts.get(
                                CONF_TR_KEEPALIVE_INTERVAL,
                                DEFAULT_TR_KEEPALIVE_INTERVAL,
                            )
                        ),
                    )
                ] = vol.All(
                    vol.Coerce(int),
                    vol.Range(
                        min=MIN_TR_KEEPALIVE_INTERVAL, max=MAX_TR_KEEPALIVE_INTERVAL
                    ),
                )
                schema_dict[
                    vol.Optional(
                        CONF_TR_WS_KEEPALIVE,
                        default=bool(
                            opts.get(CONF_TR_WS_KEEPALIVE, DEFAULT_TR_WS_KEEPALIVE)
                        ),
                    )
                ] = bool
                schema_dict[
                    vol.Optional(
                        CONF_TR_ADDON_URL,
                        default=str(opts.get(CONF_TR_ADDON_URL, "") or ""),
                    )
                ] = str
                schema_dict[vol.Optional(CONF_TR_ADDON_TOKEN, default="")] = (
                    TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
                )
            schema_dict[
                vol.Optional(
                    "keep_cached_on_unavailable",
                    default=opts.get("keep_cached_on_unavailable", True),
                )
            ] = bool
            schema_dict[
                vol.Optional(
                    "keep_cache_on_remove",
                    default=opts.get("keep_cache_on_remove", False),
                )
            ] = bool
            return self.async_show_form(
                step_id="init",
                data_schema=vol.Schema(schema_dict),
                description_placeholders={
                    "detected_integrations": self._config_entry.title or conn_type
                },
            )

        from .discovery import is_paper_trading_entry
        from .mariadb_kv import async_detect_mariadb

        include_paper = bool(
            opts.get(CONF_INCLUDE_PAPER_TRADING, DEFAULT_INCLUDE_PAPER_TRADING)
        )
        fints_entries = [
            e
            for e in self.hass.config_entries.async_entries(DOMAIN)
            if e.disabled_by is None
            and e.entry_id != self._config_entry.entry_id
            and e.data.get(CONF_CONNECTION_TYPE) != "hub"
            and (include_paper or not is_paper_trading_entry(e))
        ]
        tr_entries = [
            e
            for e in self.hass.config_entries.async_entries("traderepublic")
            if e.disabled_by is None
        ]
        t212_entries = [
            e
            for e in self.hass.config_entries.async_entries("trading212")
            if e.disabled_by is None
        ]
        detected_labels: list[str] = []
        if fints_entries:
            detected_labels.extend(
                e.title or f"FinTS ({e.entry_id[:6]})" for e in fints_entries
            )
        if tr_entries:
            detected_labels.extend(e.title or "Trade Republic" for e in tr_entries)
        if t212_entries:
            detected_labels.extend(e.title or "Trading 212" for e in t212_entries)

        maria_probe = await async_detect_mariadb()
        if maria_probe.get("detected"):
            detected_labels.append(
                f"MariaDB ({maria_probe['host']}:{maria_probe['port']})"
            )
        detected_summary = (
            ", ".join(detected_labels) if detected_labels else "None detected"
        )
        schema = build_hub_options_schema(
            dict(opts),
            fints_entries=fints_entries,
            tr_entries=tr_entries,
            t212_entries=t212_entries,
            include_paper=include_paper,
            hub_coord=hub_coord,
        )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            description_placeholders={"detected_integrations": detected_summary},
        )
