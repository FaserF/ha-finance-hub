"""WebSocket API for live 1:1 Config Flow <-> Web UI options synchronization."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol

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
    CONF_TRANSACTION_DAYS,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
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
    DEFAULT_TR_SCAN_INTERVAL,
    DEFAULT_TRANSACTION_DAYS,
    DOMAIN,
    MIN_PSD2_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    MIN_TR_SCAN_INTERVAL,
    PWA_AUTH_INGRESS_ONLY,
    PWA_AUTH_NONE,
    PWA_AUTH_OIDC,
)
from .discovery import is_paper_trading_entry
from .hub_coordinator import CONF_INCLUDED_FINTS_ENTRIES
from .mariadb_kv import async_detect_mariadb, async_test_mariadb_connection

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _min_interval_for(conn_type: str) -> tuple[int, int]:
    if conn_type == CONNECTION_TYPE_TR_NATIVE:
        return DEFAULT_TR_SCAN_INTERVAL, MIN_TR_SCAN_INTERVAL
    if conn_type == CONNECTION_TYPE_ENABLE_BANKING:
        return DEFAULT_PSD2_SCAN_INTERVAL, MIN_PSD2_SCAN_INTERVAL
    return DEFAULT_SCAN_INTERVAL, MIN_SCAN_INTERVAL


def _serialize_hub_entry(hass: HomeAssistant, entry: Any) -> dict[str, Any]:
    opts = dict(entry.options or {})
    include_paper = bool(
        opts.get(CONF_INCLUDE_PAPER_TRADING, DEFAULT_INCLUDE_PAPER_TRADING)
    )
    fints_entries = [
        {"entry_id": e.entry_id, "title": str(e.title or f"FinTS ({e.entry_id[:6]})")}
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.disabled_by is None
        and dict(e.data or {}).get(CONF_CONNECTION_TYPE) != CONNECTION_TYPE_HUB
        and (include_paper or not is_paper_trading_entry(e))
    ]
    tr_entries = [
        e
        for e in hass.config_entries.async_entries("traderepublic")
        if e.disabled_by is None
    ]
    t212_entries = [
        e
        for e in hass.config_entries.async_entries("trading212")
        if e.disabled_by is None
    ]
    return {
        "entry_id": entry.entry_id,
        "title": str(entry.title or "Finance & Banking Hub"),
        "available_fints_entries": fints_entries,
        "has_tr_entries": bool(tr_entries),
        "has_t212_entries": bool(t212_entries),
        "mariadb_password_set": bool(opts.get(CONF_MARIADB_PASSWORD)),
        "destatis_token_set": bool(opts.get(CONF_DESTATIS_API_TOKEN)),
        "options": {
            CONF_INCLUDED_FINTS_ENTRIES: [
                eid
                for eid in opts.get(
                    CONF_INCLUDED_FINTS_ENTRIES, [f["entry_id"] for f in fints_entries]
                )
                if eid != entry.entry_id
            ],
            CONF_DISCOVER_TRADEREPUBLIC: bool(
                opts.get(CONF_DISCOVER_TRADEREPUBLIC, True)
            ),
            CONF_DISCOVER_TRADING212: bool(opts.get(CONF_DISCOVER_TRADING212, True)),
            CONF_INCLUDE_PAPER_TRADING: include_paper,
            CONF_INFLATION_MODE: str(
                opts.get(CONF_INFLATION_MODE, DEFAULT_INFLATION_MODE)
            ),
            CONF_INFLATION_RATE: float(
                opts.get(CONF_INFLATION_RATE, DEFAULT_INFLATION_RATE)
            ),
            CONF_ENABLE_GRANULAR_ENTITIES: bool(
                opts.get(CONF_ENABLE_GRANULAR_ENTITIES, False)
            ),
            CONF_MARIADB_ENABLED: bool(opts.get(CONF_MARIADB_ENABLED, False)),
            CONF_MARIADB_HOST: str(opts.get(CONF_MARIADB_HOST, DEFAULT_MARIADB_HOST)),
            CONF_MARIADB_PORT: int(opts.get(CONF_MARIADB_PORT, DEFAULT_MARIADB_PORT)),
            CONF_MARIADB_DATABASE: str(
                opts.get(CONF_MARIADB_DATABASE, DEFAULT_MARIADB_DATABASE)
            ),
            CONF_MARIADB_USER: str(opts.get(CONF_MARIADB_USER, DEFAULT_MARIADB_USER)),
            CONF_RETENTION_DAYS: int(
                opts.get(CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS) or 0
            ),
            CONF_MACRO_SCAN_INTERVAL_DAYS: int(
                opts.get(
                    CONF_MACRO_SCAN_INTERVAL_DAYS, DEFAULT_MACRO_SCAN_INTERVAL_DAYS
                )
                or DEFAULT_MACRO_SCAN_INTERVAL_DAYS
            ),
            CONF_FF_BACKFILL_ENABLED: bool(opts.get(CONF_FF_BACKFILL_ENABLED, False)),
            CONF_AMORTIZE_ANNUAL_IN_STATS: bool(
                opts.get(CONF_AMORTIZE_ANNUAL_IN_STATS, False)
            ),
            CONF_PWA_AUTH_MODE: str(
                opts.get(CONF_PWA_AUTH_MODE, DEFAULT_PWA_AUTH_MODE)
            ),
            CONF_PWA_ALLOWED_GROUPS: str(
                opts.get(CONF_PWA_ALLOWED_GROUPS, DEFAULT_PWA_ALLOWED_GROUPS)
            ),
            CONF_PAPERLESS_PENDING_MAX_AGE_DAYS: int(opts.get(CONF_PAPERLESS_PENDING_MAX_AGE_DAYS, DEFAULT_PAPERLESS_PENDING_MAX_AGE_DAYS)),
            CONF_AI_ENABLED: bool(opts.get(CONF_AI_ENABLED, False)),
            CONF_AI_ENTITY_ID: str(opts.get(CONF_AI_ENTITY_ID, "") or ""),
            CONF_AI_DOC_MATCHING: bool(opts.get(CONF_AI_DOC_MATCHING, True)),
            CONF_AI_FORECAST: bool(opts.get(CONF_AI_FORECAST, True)),
            CONF_AI_YOY_REVIEW: bool(opts.get(CONF_AI_YOY_REVIEW, True)),
            CONF_AI_CATEGORIZATION: bool(opts.get(CONF_AI_CATEGORIZATION, False)),
            CONF_AI_REFRESH_HOURS: int(opts.get(CONF_AI_REFRESH_HOURS, 24) or 24),
            CONF_AI_NOTIFY_SERVICE: str(opts.get(CONF_AI_NOTIFY_SERVICE, "") or ""),
        },
    }


def _serialize_conn_entry(entry: Any) -> dict[str, Any]:
    conn_type = str((entry.data or {}).get(CONF_CONNECTION_TYPE) or "fints")
    default_int, min_int = _min_interval_for(conn_type)
    opts = dict(entry.options or {})
    data = dict(entry.data or {})
    return {
        "entry_id": entry.entry_id,
        "title": str(entry.title or conn_type),
        "connection_type": conn_type,
        "min_interval": min_int,
        "options": {
            CONF_SCAN_INTERVAL: max(
                min_int,
                int(
                    opts.get(
                        CONF_SCAN_INTERVAL, data.get(CONF_SCAN_INTERVAL, default_int)
                    )
                ),
            ),
            CONF_TRANSACTION_DAYS: max(
                1,
                int(
                    opts.get(
                        CONF_TRANSACTION_DAYS,
                        data.get(CONF_TRANSACTION_DAYS, DEFAULT_TRANSACTION_DAYS),
                    )
                ),
            ),
            CONF_FETCH_TRANSACTIONS: bool(
                opts.get(CONF_FETCH_TRANSACTIONS, DEFAULT_FETCH_TRANSACTIONS)
            ),
            CONF_PRODUCT_ID: str(
                opts.get(CONF_PRODUCT_ID, data.get(CONF_PRODUCT_ID, DEFAULT_PRODUCT_ID))
            ),
            CONF_TAN_MEDIUM: str(
                opts.get(CONF_TAN_MEDIUM, data.get(CONF_TAN_MEDIUM, ""))
            ),
            "keep_cached_on_unavailable": bool(
                opts.get("keep_cached_on_unavailable", True)
            ),
            "keep_cache_on_remove": bool(opts.get("keep_cache_on_remove", False)),
        },
    }


HUB_ALLOWED_OPTION_KEYS = frozenset(
    {
        CONF_INCLUDED_FINTS_ENTRIES,
        CONF_DISCOVER_TRADEREPUBLIC,
        CONF_DISCOVER_TRADING212,
        CONF_INCLUDE_PAPER_TRADING,
        CONF_INFLATION_MODE,
        CONF_INFLATION_RATE,
        CONF_ENABLE_GRANULAR_ENTITIES,
        CONF_MARIADB_ENABLED,
        CONF_MARIADB_HOST,
        CONF_MARIADB_PORT,
        CONF_MARIADB_DATABASE,
        CONF_MARIADB_USER,
        CONF_MARIADB_PASSWORD,
        CONF_RETENTION_DAYS,
        CONF_MACRO_SCAN_INTERVAL_DAYS,
        CONF_DESTATIS_API_TOKEN,
        CONF_FF_BACKFILL_ENABLED,
        CONF_AI_CATEGORIZATION,
    CONF_AI_DOC_MATCHING,
    CONF_AI_ENABLED,
    CONF_AI_ENTITY_ID,
    CONF_AI_FORECAST,
    CONF_AI_NOTIFY_SERVICE,
    CONF_AI_REFRESH_HOURS,
    CONF_AI_YOY_REVIEW,
    CONF_AMORTIZE_ANNUAL_IN_STATS,
        CONF_PWA_AUTH_MODE,
        CONF_PWA_ALLOWED_GROUPS,
        CONF_PAPERLESS_PENDING_MAX_AGE_DAYS,
        CONF_AI_ENABLED,
        CONF_AI_ENTITY_ID,
        CONF_AI_DOC_MATCHING,
        CONF_AI_FORECAST,
        CONF_AI_YOY_REVIEW,
        CONF_AI_CATEGORIZATION,
        CONF_AI_REFRESH_HOURS,
        CONF_AI_NOTIFY_SERVICE,
    }
)
CONN_ALLOWED_OPTION_KEYS = frozenset(
    {
        CONF_SCAN_INTERVAL,
        CONF_TRANSACTION_DAYS,
        CONF_FETCH_TRANSACTIONS,
        CONF_PRODUCT_ID,
        CONF_TAN_MEDIUM,
        "keep_cached_on_unavailable",
        "keep_cache_on_remove",
    }
)
FORBIDDEN_OPTION_KEYS = frozenset(
    {
        "mcp_api_token",
        "mcp_enabled",
        "mcp_read_only",
        "mcp_allow_trading",
    }
)


def async_register_options_ws(hass: HomeAssistant, websocket_api: Any) -> None:
    """Register live 1:1 Config Flow <-> Web UI options WebSocket commands."""

    @websocket_api.websocket_command({"type": "finance_hub/get_all_options"})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_get_all_options(
        hass: HomeAssistant,
        connection: Any,
        msg: dict[str, Any],
    ) -> None:
        hub_payload: dict[str, Any] | None = None
        entries_payload: list[dict[str, Any]] = []
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.disabled_by is not None:
                continue
            ctype = str(dict(entry.data or {}).get(CONF_CONNECTION_TYPE) or "fints")
            if ctype == CONNECTION_TYPE_HUB:
                hub_payload = _serialize_hub_entry(hass, entry)
            else:
                entries_payload.append(_serialize_conn_entry(entry))
        mariadb_detected = await async_detect_mariadb()
        connection.send_result(
            msg["id"],
            {
                "hub": hub_payload,
                "entries": entries_payload,
                "mariadb_detected": mariadb_detected,
            },
        )

    update_schema: dict[Any, Any] = {
        "type": "finance_hub/update_entry_options",
        vol.Required("entry_id"): str,
        vol.Required("options"): dict,
        vol.Optional("confirm_disable_auth", default=False): bool,
    }

    @websocket_api.websocket_command(update_schema)
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_update_entry_options(
        hass: HomeAssistant,
        connection: Any,
        msg: dict[str, Any],
    ) -> None:
        entry = hass.config_entries.async_get_entry(msg["entry_id"])
        if entry is None or entry.domain != DOMAIN:
            connection.send_error(msg["id"], "not_found", "Config entry not found")
            return
        updated = dict(entry.options or {})
        incoming = dict(msg["options"] or {})
        conn_type = str(dict(entry.data or {}).get(CONF_CONNECTION_TYPE) or "fints")
        _, min_int = _min_interval_for(conn_type)
        allowed_keys = (
            HUB_ALLOWED_OPTION_KEYS
            if conn_type == CONNECTION_TYPE_HUB
            else CONN_ALLOWED_OPTION_KEYS
        )
        disallowed = sorted(
            k for k in incoming if k in FORBIDDEN_OPTION_KEYS or k not in allowed_keys
        )
        if disallowed:
            connection.send_error(
                msg["id"],
                "invalid_option",
                f"Disallowed option key(s): {', '.join(disallowed)}",
            )
            return

        if not incoming.get(CONF_MARIADB_PASSWORD):
            incoming.pop(CONF_MARIADB_PASSWORD, None)
        if not incoming.get(CONF_DESTATIS_API_TOKEN):
            incoming.pop(CONF_DESTATIS_API_TOKEN, None)
        if CONF_SCAN_INTERVAL in incoming:
            incoming[CONF_SCAN_INTERVAL] = max(
                min_int, int(incoming[CONF_SCAN_INTERVAL])
            )
        if CONF_TRANSACTION_DAYS in incoming:
            incoming[CONF_TRANSACTION_DAYS] = max(
                1, min(365, int(incoming[CONF_TRANSACTION_DAYS]))
            )
        if CONF_INFLATION_RATE in incoming:
            incoming[CONF_INFLATION_RATE] = max(
                0.0, min(50.0, float(incoming[CONF_INFLATION_RATE]))
            )
        if CONF_MARIADB_PORT in incoming:
            incoming[CONF_MARIADB_PORT] = max(
                1, min(65535, int(incoming[CONF_MARIADB_PORT]))
            )
        if CONF_RETENTION_DAYS in incoming:
            incoming[CONF_RETENTION_DAYS] = max(
                0, min(36500, int(incoming[CONF_RETENTION_DAYS]))
            )
        if CONF_MACRO_SCAN_INTERVAL_DAYS in incoming:
            incoming[CONF_MACRO_SCAN_INTERVAL_DAYS] = max(
                1, min(30, int(incoming[CONF_MACRO_SCAN_INTERVAL_DAYS]))
            )
        if CONF_PWA_AUTH_MODE in incoming:
            mode = str(incoming[CONF_PWA_AUTH_MODE] or "").strip().lower()
            if mode not in (PWA_AUTH_INGRESS_ONLY, PWA_AUTH_OIDC, PWA_AUTH_NONE):
                connection.send_error(
                    msg["id"],
                    "invalid_option",
                    f"Invalid pwa_auth_mode: {mode}",
                )
                return
            if mode == PWA_AUTH_NONE and not msg.get("confirm_disable_auth"):
                connection.send_error(
                    msg["id"],
                    "auth_downgrade_blocked",
                    "Disabling PWA authentication requires explicit confirmation",
                )
                return
            incoming[CONF_PWA_AUTH_MODE] = mode
        if CONF_PWA_ALLOWED_GROUPS in incoming:
            incoming[CONF_PWA_ALLOWED_GROUPS] = str(
                incoming[CONF_PWA_ALLOWED_GROUPS] or DEFAULT_PWA_ALLOWED_GROUPS
            ).strip()

        if CONF_INCLUDED_FINTS_ENTRIES in incoming and isinstance(
            incoming[CONF_INCLUDED_FINTS_ENTRIES], list
        ):
            hub_ids = {
                e.entry_id
                for e in hass.config_entries.async_entries(DOMAIN)
                if dict(e.data or {}).get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB
            }
            incoming[CONF_INCLUDED_FINTS_ENTRIES] = [
                eid
                for eid in incoming[CONF_INCLUDED_FINTS_ENTRIES]
                if eid != entry.entry_id and eid not in hub_ids
            ]
        updated.update(incoming)
        hass.config_entries.async_update_entry(entry, options=updated)
        safe_opts = {
            k: v
            for k, v in updated.items()
            if k not in (CONF_MARIADB_PASSWORD, CONF_DESTATIS_API_TOKEN)
        }
        connection.send_result(
            msg["id"], {"ok": True, "entry_id": entry.entry_id, "options": safe_opts}
        )

    test_db_schema: dict[Any, Any] = {
        "type": "finance_hub/test_mariadb",
        vol.Optional("host"): str,
        vol.Optional("port"): int,
        vol.Optional("database"): str,
        vol.Optional("user"): str,
        vol.Optional("password"): str,
    }

    @websocket_api.websocket_command(test_db_schema)
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_test_mariadb(
        hass: HomeAssistant,
        connection: Any,
        msg: dict[str, Any],
    ) -> None:
        hub_opts: dict[str, Any] = {}
        for entry in hass.config_entries.async_entries(DOMAIN):
            if dict(entry.data or {}).get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB:
                hub_opts = dict(entry.options or {})
                break
        host = str(
            msg.get("host") or hub_opts.get(CONF_MARIADB_HOST, DEFAULT_MARIADB_HOST)
        )
        port = int(
            msg.get("port") or hub_opts.get(CONF_MARIADB_PORT, DEFAULT_MARIADB_PORT)
        )
        database = str(
            msg.get("database")
            or hub_opts.get(CONF_MARIADB_DATABASE, DEFAULT_MARIADB_DATABASE)
        )
        user = str(
            msg.get("user") or hub_opts.get(CONF_MARIADB_USER, DEFAULT_MARIADB_USER)
        )
        password = str(msg.get("password") or hub_opts.get(CONF_MARIADB_PASSWORD, ""))
        res = await async_test_mariadb_connection(
            hass,
            host=host,
            port=port,
            database=database,
            user=user,
            password=password,
        )
        connection.send_result(msg["id"], res)

    @websocket_api.websocket_command({"type": "finance_hub/refresh_macro"})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_refresh_macro(
        hass: HomeAssistant,
        connection: Any,
        msg: dict[str, Any],
    ) -> None:
        from .hub_coordinator import HUB_COORDINATOR_KEY

        hub = hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if hub is None:
            connection.send_error(msg["id"], "not_ready", "Finance Hub is not loaded")
            return
        macro = await hub.async_refresh_macro(force=True)
        await hub.async_recompute()
        connection.send_result(msg["id"], {"ok": True, "macro": macro})

    websocket_api.async_register_command(hass, ws_get_all_options)
    websocket_api.async_register_command(hass, ws_update_entry_options)
    websocket_api.async_register_command(hass, ws_test_mariadb)
    websocket_api.async_register_command(hass, ws_refresh_macro)
