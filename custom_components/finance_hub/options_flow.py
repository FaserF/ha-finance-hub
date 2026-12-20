"""Config flow and Options flow for FinTS Banking."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_AI_CATEGORIZATION,
    CONF_AI_DOC_MATCHING,
    CONF_AI_ENABLED,
    CONF_AI_ENTITY_ID,
    CONF_AI_FORECAST,
    CONF_AI_NOTIFY_SERVICE,
    CONF_AI_REFRESH_HOURS,
    CONF_AI_YOY_REVIEW,
    CONF_AMORTIZE_ANNUAL_IN_STATS,
    CONF_CONNECTION_TYPE,
    CONF_DESTATIS_API_TOKEN,
    CONF_DISCOVER_TRADEREPUBLIC,
    CONF_DISCOVER_TRADING212,
    CONF_ENABLE_GRANULAR_ENTITIES,
    CONF_FETCH_TRANSACTIONS,
    CONF_FF_BACKFILL_ENABLED,
    CONF_INCLUDE_PAPER_TRADING,
    CONF_INFLATION_MODE,
    CONF_INFLATION_RATE,
    CONF_MACRO_SCAN_INTERVAL_DAYS,
    CONF_MARIADB_DATABASE,
    CONF_MARIADB_ENABLED,
    CONF_MARIADB_HOST,
    CONF_MARIADB_PASSWORD,
    CONF_MARIADB_PORT,
    CONF_MARIADB_USER,
    CONF_PAPERLESS_PENDING_MAX_AGE_DAYS,
    CONF_PRODUCT_ID,
    CONF_PWA_ALLOWED_GROUPS,
    CONF_PWA_AUTH_MODE,
    CONF_RETENTION_DAYS,
    CONF_SCAN_INTERVAL,
    CONF_TAN_MEDIUM,
    CONF_TR_ADDON_TOKEN,
    CONF_TR_ADDON_URL,
    CONF_TR_KEEPALIVE_INTERVAL,
    CONF_TR_WS_KEEPALIVE,
    CONF_TRANSACTION_DAYS,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_AI_REFRESH_HOURS,
    DEFAULT_FETCH_TRANSACTIONS,
    DEFAULT_INCLUDE_PAPER_TRADING,
    DEFAULT_INFLATION_MODE,
    DEFAULT_INFLATION_RATE,
    DEFAULT_MACRO_SCAN_INTERVAL_DAYS,
    DEFAULT_MARIADB_DATABASE,
    DEFAULT_MARIADB_HOST,
    DEFAULT_MARIADB_PORT,
    DEFAULT_MARIADB_USER,
    DEFAULT_PAPERLESS_PENDING_MAX_AGE_DAYS,
    DEFAULT_PRODUCT_ID,
    DEFAULT_PSD2_SCAN_INTERVAL,
    DEFAULT_PWA_ALLOWED_GROUPS,
    DEFAULT_PWA_AUTH_MODE,
    DEFAULT_RETENTION_DAYS,
    DEFAULT_SCAN_INTERVAL,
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
    PWA_AUTH_INGRESS_ONLY,
    PWA_AUTH_NONE,
    PWA_AUTH_OIDC,
)
from .hub_coordinator import (
    CONF_INCLUDED_FINTS_ENTRIES,
    ECB_DE_HICP_URL,
    HUB_COORDINATOR_KEY,
    async_fetch_ecb_rate,
)

_LOGGER = logging.getLogger(__name__)


class FinTSOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options for FinTS Banking."""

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
            if not updated.get(CONF_MARIADB_PASSWORD):
                existing_pw = self._config_entry.options.get(CONF_MARIADB_PASSWORD, "")
                if existing_pw:
                    updated[CONF_MARIADB_PASSWORD] = existing_pw
            if not updated.get(CONF_DESTATIS_API_TOKEN):
                existing_destatis = self._config_entry.options.get(
                    CONF_DESTATIS_API_TOKEN, ""
                )
                if existing_destatis:
                    updated[CONF_DESTATIS_API_TOKEN] = existing_destatis
            if not updated.get(CONF_TR_ADDON_TOKEN):
                existing_addon_token = self._config_entry.options.get(
                    CONF_TR_ADDON_TOKEN, ""
                )
                if existing_addon_token:
                    updated[CONF_TR_ADDON_TOKEN] = existing_addon_token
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
        current_interval = self._config_entry.options.get(
            CONF_SCAN_INTERVAL,
            self._config_entry.data.get(CONF_SCAN_INTERVAL, default_interval),
        )
        current_product_id = self._config_entry.options.get(
            CONF_PRODUCT_ID,
            self._config_entry.data.get(CONF_PRODUCT_ID, DEFAULT_PRODUCT_ID),
        )
        current_tan_medium = self._config_entry.options.get(
            CONF_TAN_MEDIUM,
            self._config_entry.data.get(CONF_TAN_MEDIUM, ""),
        )

        current_days = self._config_entry.options.get(
            CONF_TRANSACTION_DAYS,
            self._config_entry.data.get(
                CONF_TRANSACTION_DAYS, DEFAULT_TRANSACTION_DAYS
            ),
        )

        opts = self._config_entry.options
        conn_type = str(self._config_entry.data.get(CONF_CONNECTION_TYPE) or "fints")
        schema_dict: dict[Any, Any] = {}

        if conn_type != "hub":
            schema_dict[
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=max(current_interval, min_interval),
                )
            ] = vol.All(vol.Coerce(int), vol.Range(min=min_interval))
            if conn_type in ("fints", CONNECTION_TYPE_ENABLE_BANKING):
                schema_dict[
                    vol.Optional(
                        CONF_TRANSACTION_DAYS,
                        default=max(current_days, 1),
                    )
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
                        min=MIN_TR_KEEPALIVE_INTERVAL,
                        max=MAX_TR_KEEPALIVE_INTERVAL,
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
        detected_labels: list[str] = []
        fints_entries = [
            e
            for e in self.hass.config_entries.async_entries(DOMAIN)
            if e.disabled_by is None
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

        fints_options = [
            SelectOptionDict(
                value=e.entry_id,
                label=str(e.title or f"FinTS ({e.entry_id[:6]})"),
            )
            for e in fints_entries
        ]
        default_included = self._config_entry.options.get(
            CONF_INCLUDED_FINTS_ENTRIES,
            [e.entry_id for e in fints_entries],
        )

        if fints_options:
            schema_dict[
                vol.Optional(CONF_INCLUDED_FINTS_ENTRIES, default=default_included)
            ] = SelectSelector(
                SelectSelectorConfig(
                    options=fints_options,
                    multiple=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )
        if tr_entries:
            schema_dict[
                vol.Optional(
                    CONF_DISCOVER_TRADEREPUBLIC,
                    default=opts.get(CONF_DISCOVER_TRADEREPUBLIC, True),
                )
            ] = bool
        if t212_entries:
            schema_dict[
                vol.Optional(
                    CONF_DISCOVER_TRADING212,
                    default=opts.get(CONF_DISCOVER_TRADING212, True),
                )
            ] = bool
        schema_dict[
            vol.Optional(
                CONF_INCLUDE_PAPER_TRADING,
                default=include_paper,
            )
        ] = bool

        current_inflation_mode = opts.get(CONF_INFLATION_MODE, DEFAULT_INFLATION_MODE)
        current_inflation_rate = opts.get(CONF_INFLATION_RATE, DEFAULT_INFLATION_RATE)
        if current_inflation_mode == "auto" and hub_coord is not None:
            cached = hub_coord.history_store.data.get("inflation_cache")
            if isinstance(cached, dict) and "rate" in cached:
                current_inflation_rate = float(cached["rate"])
            else:
                hub_portfolio = (hub_coord.data or {}).get("portfolio")
                if (
                    isinstance(hub_portfolio, dict)
                    and hub_portfolio.get("inflation_rate") is not None
                ):
                    current_inflation_rate = float(hub_portfolio["inflation_rate"])

        schema_dict[
            vol.Optional(CONF_INFLATION_MODE, default=current_inflation_mode)
        ] = SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value="auto", label="Auto (ECB Germany HICP)"),
                    SelectOptionDict(value="manual", label="Manual fixed rate"),
                ],
                mode=SelectSelectorMode.DROPDOWN,
            )
        )
        schema_dict[
            vol.Optional(CONF_INFLATION_RATE, default=current_inflation_rate)
        ] = vol.All(vol.Coerce(float), vol.Range(min=0.0, max=50.0))
        schema_dict[
            vol.Optional(
                CONF_ENABLE_GRANULAR_ENTITIES,
                default=opts.get(CONF_ENABLE_GRANULAR_ENTITIES, False),
            )
        ] = bool
        schema_dict[
            vol.Optional(
                CONF_MARIADB_ENABLED, default=opts.get(CONF_MARIADB_ENABLED, False)
            )
        ] = bool
        schema_dict[
            vol.Optional(
                CONF_MARIADB_HOST,
                default=self._config_entry.options.get(
                    CONF_MARIADB_HOST, DEFAULT_MARIADB_HOST
                ),
            )
        ] = str
        schema_dict[
            vol.Optional(
                CONF_MARIADB_PORT,
                default=self._config_entry.options.get(
                    CONF_MARIADB_PORT, DEFAULT_MARIADB_PORT
                ),
            )
        ] = vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))
        schema_dict[
            vol.Optional(
                CONF_MARIADB_DATABASE,
                default=self._config_entry.options.get(
                    CONF_MARIADB_DATABASE, DEFAULT_MARIADB_DATABASE
                ),
            )
        ] = str
        schema_dict[
            vol.Optional(
                CONF_MARIADB_USER,
                default=self._config_entry.options.get(
                    CONF_MARIADB_USER, DEFAULT_MARIADB_USER
                ),
            )
        ] = str
        schema_dict[
            vol.Optional(
                CONF_MARIADB_PASSWORD,
                default="",
            )
        ] = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
        schema_dict[
            vol.Optional(
                CONF_RETENTION_DAYS,
                default=int(
                    self._config_entry.options.get(
                        CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS
                    )
                    or 0
                ),
            )
        ] = vol.All(vol.Coerce(int), vol.Range(min=0, max=36500))
        schema_dict[
            vol.Optional(
                CONF_MACRO_SCAN_INTERVAL_DAYS,
                default=int(
                    self._config_entry.options.get(
                        CONF_MACRO_SCAN_INTERVAL_DAYS, DEFAULT_MACRO_SCAN_INTERVAL_DAYS
                    )
                    or DEFAULT_MACRO_SCAN_INTERVAL_DAYS
                ),
            )
        ] = vol.All(vol.Coerce(int), vol.Range(min=1, max=30))
        schema_dict[
            vol.Optional(
                CONF_DESTATIS_API_TOKEN,
                default="",
            )
        ] = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
        schema_dict[
            vol.Optional(
                CONF_FF_BACKFILL_ENABLED,
                default=bool(opts.get(CONF_FF_BACKFILL_ENABLED, False)),
            )
        ] = bool
        schema_dict[
            vol.Optional(
                CONF_AMORTIZE_ANNUAL_IN_STATS,
                default=bool(opts.get(CONF_AMORTIZE_ANNUAL_IN_STATS, False)),
            )
        ] = bool
        schema_dict[
            vol.Optional(
                CONF_PAPERLESS_PENDING_MAX_AGE_DAYS,
                default=int(
                    opts.get(
                        CONF_PAPERLESS_PENDING_MAX_AGE_DAYS,
                        DEFAULT_PAPERLESS_PENDING_MAX_AGE_DAYS,
                    )
                ),
            )
        ] = vol.All(vol.Coerce(int), vol.Range(min=0, max=3650))
        schema_dict[
            vol.Optional(
                CONF_AI_ENABLED, default=bool(opts.get(CONF_AI_ENABLED, False))
            )
        ] = bool
        schema_dict[
            vol.Optional(
                CONF_AI_ENTITY_ID, default=str(opts.get(CONF_AI_ENTITY_ID) or "")
            )
        ] = EntitySelector(EntitySelectorConfig(domain=["conversation", "ai_task"]))
        for key in (
            CONF_AI_DOC_MATCHING,
            CONF_AI_FORECAST,
            CONF_AI_YOY_REVIEW,
            CONF_AI_CATEGORIZATION,
        ):
            schema_dict[vol.Optional(key, default=bool(opts.get(key, True)))] = bool
        schema_dict[
            vol.Optional(
                CONF_AI_REFRESH_HOURS,
                default=int(opts.get(CONF_AI_REFRESH_HOURS, DEFAULT_AI_REFRESH_HOURS)),
            )
        ] = vol.All(vol.Coerce(int), vol.Range(min=1, max=720))
        schema_dict[
            vol.Optional(
                CONF_AI_NOTIFY_SERVICE,
                default=str(opts.get(CONF_AI_NOTIFY_SERVICE) or ""),
            )
        ] = str
        schema_dict[
            vol.Optional(
                CONF_PWA_AUTH_MODE,
                default=str(opts.get(CONF_PWA_AUTH_MODE, DEFAULT_PWA_AUTH_MODE)),
            )
        ] = SelectSelector(
            SelectSelectorConfig(
                mode=SelectSelectorMode.DROPDOWN,
                options=[
                    SelectOptionDict(
                        value=PWA_AUTH_INGRESS_ONLY,
                        label="Ingress / HA Session Only (Default)",
                    ),
                    SelectOptionDict(
                        value=PWA_AUTH_OIDC,
                        label="Home Assistant OIDC Server SSO",
                    ),
                    SelectOptionDict(
                        value=PWA_AUTH_NONE,
                        label="None — No Login (Not Recommended)",
                    ),
                ],
            )
        )
        schema_dict[
            vol.Optional(
                CONF_PWA_ALLOWED_GROUPS,
                default=str(
                    opts.get(CONF_PWA_ALLOWED_GROUPS, DEFAULT_PWA_ALLOWED_GROUPS)
                ),
            )
        ] = str

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema_dict),
            description_placeholders={"detected_integrations": detected_summary},
        )
