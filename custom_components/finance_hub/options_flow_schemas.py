"""Schema builders for FinTSOptionsFlowHandler (Hub options)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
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
    CONF_DESTATIS_API_TOKEN,
    CONF_DISCOVER_TRADEREPUBLIC,
    CONF_DISCOVER_TRADING212,
    CONF_ENABLE_GRANULAR_ENTITIES,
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
    CONF_MCP_ALLOW_TRADING,
    CONF_MCP_API_TOKEN,
    CONF_MCP_ENABLED,
    CONF_MCP_READ_ONLY,
    CONF_PAPERLESS_PENDING_MAX_AGE_DAYS,
    CONF_PWA_ALLOWED_GROUPS,
    CONF_PWA_AUTH_MODE,
    CONF_RETENTION_DAYS,
    CONF_YAHOO_WATCHLIST_SYMBOLS,
    DEFAULT_AI_REFRESH_HOURS,
    DEFAULT_INFLATION_MODE,
    DEFAULT_INFLATION_RATE,
    DEFAULT_MACRO_SCAN_INTERVAL_DAYS,
    DEFAULT_MARIADB_DATABASE,
    DEFAULT_MARIADB_HOST,
    DEFAULT_MARIADB_PORT,
    DEFAULT_MARIADB_USER,
    DEFAULT_PAPERLESS_PENDING_MAX_AGE_DAYS,
    DEFAULT_PWA_ALLOWED_GROUPS,
    DEFAULT_PWA_AUTH_MODE,
    DEFAULT_RETENTION_DAYS,
    PWA_AUTH_INGRESS_ONLY,
    PWA_AUTH_NONE,
    PWA_AUTH_OIDC,
)
from .hub_coordinator import CONF_INCLUDED_FINTS_ENTRIES


def build_hub_options_schema(
    opts: dict[str, Any],
    *,
    fints_entries: list[Any],
    tr_entries: list[Any],
    t212_entries: list[Any],
    include_paper: bool,
    hub_coord: Any,
) -> vol.Schema:
    """Construct the voluptuous schema for Wealth & Portfolio Hub options."""
    schema_dict: dict[Any, Any] = {}
    fints_options = [
        SelectOptionDict(
            value=e.entry_id,
            label=str(e.title or f"FinTS ({e.entry_id[:6]})"),
        )
        for e in fints_entries
    ]
    valid_ids = {e.entry_id for e in fints_entries}
    raw_included = opts.get(CONF_INCLUDED_FINTS_ENTRIES)
    if isinstance(raw_included, list):
        default_included = [eid for eid in raw_included if eid in valid_ids]
    else:
        default_included = [e.entry_id for e in fints_entries]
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
    schema_dict[vol.Optional(CONF_INCLUDE_PAPER_TRADING, default=include_paper)] = bool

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

    schema_dict[vol.Optional(CONF_INFLATION_MODE, default=current_inflation_mode)] = (
        SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value="auto", label="Auto (ECB Germany HICP)"),
                    SelectOptionDict(value="manual", label="Manual fixed rate"),
                ],
                mode=SelectSelectorMode.DROPDOWN,
            )
        )
    )
    schema_dict[vol.Optional(CONF_INFLATION_RATE, default=current_inflation_rate)] = (
        vol.All(vol.Coerce(float), vol.Range(min=0.0, max=50.0))
    )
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
            CONF_MARIADB_HOST, default=opts.get(CONF_MARIADB_HOST, DEFAULT_MARIADB_HOST)
        )
    ] = str
    schema_dict[
        vol.Optional(
            CONF_MARIADB_PORT, default=opts.get(CONF_MARIADB_PORT, DEFAULT_MARIADB_PORT)
        )
    ] = vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))
    schema_dict[
        vol.Optional(
            CONF_MARIADB_DATABASE,
            default=opts.get(CONF_MARIADB_DATABASE, DEFAULT_MARIADB_DATABASE),
        )
    ] = str
    schema_dict[
        vol.Optional(
            CONF_MARIADB_USER, default=opts.get(CONF_MARIADB_USER, DEFAULT_MARIADB_USER)
        )
    ] = str
    schema_dict[vol.Optional(CONF_MARIADB_PASSWORD, default="")] = TextSelector(
        TextSelectorConfig(type=TextSelectorType.PASSWORD)
    )
    schema_dict[
        vol.Optional(
            CONF_RETENTION_DAYS,
            default=int(opts.get(CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS) or 0),
        )
    ] = vol.All(vol.Coerce(int), vol.Range(min=0, max=36500))
    schema_dict[
        vol.Optional(
            CONF_MACRO_SCAN_INTERVAL_DAYS,
            default=int(
                opts.get(
                    CONF_MACRO_SCAN_INTERVAL_DAYS, DEFAULT_MACRO_SCAN_INTERVAL_DAYS
                )
                or DEFAULT_MACRO_SCAN_INTERVAL_DAYS
            ),
        )
    ] = vol.All(vol.Coerce(int), vol.Range(min=1, max=30))
    schema_dict[vol.Optional(CONF_DESTATIS_API_TOKEN, default="")] = TextSelector(
        TextSelectorConfig(type=TextSelectorType.PASSWORD)
    )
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
        vol.Optional(CONF_AI_ENABLED, default=bool(opts.get(CONF_AI_ENABLED, False)))
    ] = bool
    ai_entity_id = str(opts.get(CONF_AI_ENTITY_ID) or "").strip()
    ai_entity_key = (
        vol.Optional(CONF_AI_ENTITY_ID, default=ai_entity_id)
        if ai_entity_id
        else vol.Optional(CONF_AI_ENTITY_ID)
    )
    schema_dict[ai_entity_key] = EntitySelector(
        EntitySelectorConfig(domain=["conversation", "ai_task"])
    )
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
            default=str(opts.get(CONF_PWA_ALLOWED_GROUPS, DEFAULT_PWA_ALLOWED_GROUPS)),
        )
    ] = str
    schema_dict[
        vol.Optional(
            CONF_YAHOO_WATCHLIST_SYMBOLS,
            default=str(opts.get(CONF_YAHOO_WATCHLIST_SYMBOLS, "")),
        )
    ] = str
    schema_dict[
        vol.Optional(
            CONF_MCP_ENABLED,
            default=bool(opts.get(CONF_MCP_ENABLED, False)),
        )
    ] = bool
    schema_dict[
        vol.Optional(
            CONF_MCP_API_TOKEN,
            default=str(opts.get(CONF_MCP_API_TOKEN, "")),
        )
    ] = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
    schema_dict[
        vol.Optional(
            CONF_MCP_READ_ONLY,
            default=bool(opts.get(CONF_MCP_READ_ONLY, False)),
        )
    ] = bool
    schema_dict[
        vol.Optional(
            CONF_MCP_ALLOW_TRADING,
            default=bool(opts.get(CONF_MCP_ALLOW_TRADING, False)),
        )
    ] = bool
    return vol.Schema(schema_dict)
