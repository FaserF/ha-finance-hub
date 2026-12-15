"""Universal MariaDB key-value store wrapper for provider caches, tokens, and state."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_MARIADB_DATABASE,
    CONF_MARIADB_ENABLED,
    CONF_MARIADB_HOST,
    CONF_MARIADB_PASSWORD,
    CONF_MARIADB_PORT,
    CONF_MARIADB_USER,
    CONNECTION_TYPE_HUB,
    DEFAULT_MARIADB_DATABASE,
    DEFAULT_MARIADB_HOST,
    DEFAULT_MARIADB_PORT,
    DEFAULT_MARIADB_USER,
    DOMAIN,
)
from .local_db import (
    get_local_db_path,
    local_kv_load_sync,
    local_kv_remove_sync,
    local_kv_save_sync,
)

_LOGGER = logging.getLogger(__name__)

KV_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS fints_kv_store (
    store_key VARCHAR(191) PRIMARY KEY,
    payload LONGTEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def get_hub_mariadb_config(hass: HomeAssistant) -> dict[str, Any] | None:
    """Return MariaDB connection settings from the active Hub config entry if enabled."""
    entries_fn = getattr(getattr(hass, "config_entries", None), "async_entries", None)
    if not callable(entries_fn):
        return None
    for entry in entries_fn(DOMAIN):
        if getattr(entry, "disabled_by", None) is not None:
            continue
        if (entry.data or {}).get(CONF_CONNECTION_TYPE) != CONNECTION_TYPE_HUB:
            continue
        opts = entry.options or {}
        if not opts.get(CONF_MARIADB_ENABLED, False):
            return None
        host = str(opts.get(CONF_MARIADB_HOST, DEFAULT_MARIADB_HOST)).strip()
        database = str(
            opts.get(CONF_MARIADB_DATABASE, DEFAULT_MARIADB_DATABASE)
        ).strip()
        user = str(opts.get(CONF_MARIADB_USER, DEFAULT_MARIADB_USER)).strip()
        if not host or not database or not user:
            return None
        return {
            "host": host,
            "port": int(opts.get(CONF_MARIADB_PORT, DEFAULT_MARIADB_PORT)),
            "database": database,
            "user": user,
            "password": str(opts.get(CONF_MARIADB_PASSWORD, "")),
        }
    return None


def _connect_mariadb(cfg: dict[str, Any]) -> Any:
    import pymysql

    return pymysql.connect(
        host=cfg["host"],
        port=int(cfg["port"]),
        user=cfg["user"],
        password=cfg["password"],
        database=cfg["database"],
        charset="utf8mb4",
        connect_timeout=5,
        autocommit=True,
    )


def _kv_load_sync(cfg: dict[str, Any], key: str) -> tuple[bool, Any]:
    conn = _connect_mariadb(cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(KV_TABLE_SQL)
            cur.execute(
                "SELECT payload FROM fints_kv_store WHERE store_key = %s",
                (key[:191],),
            )
            row = cur.fetchone()
            if row and row[0]:
                return True, json.loads(row[0])
            return False, None
    finally:
        conn.close()


def _kv_save_sync(cfg: dict[str, Any], key: str, payload: str) -> None:
    conn = _connect_mariadb(cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(KV_TABLE_SQL)
            cur.execute(
                """
                INSERT INTO fints_kv_store (store_key, payload)
                VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE payload = VALUES(payload)
                """,
                (key[:191], payload),
            )
    finally:
        conn.close()


def _kv_remove_sync(cfg: dict[str, Any], key: str) -> None:
    conn = _connect_mariadb(cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(KV_TABLE_SQL)
            cur.execute(
                "DELETE FROM fints_kv_store WHERE store_key = %s",
                (key[:191],),
            )
    finally:
        conn.close()


def _test_connection_sync(cfg: dict[str, Any]) -> dict[str, Any]:
    conn = _connect_mariadb(cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(KV_TABLE_SQL)
            cur.execute("SHOW TABLES")
            tables = [str(r[0]) for r in cur.fetchall()]
            return {"ok": True, "tables": tables}
    finally:
        conn.close()


async def async_detect_mariadb(
    host: str = DEFAULT_MARIADB_HOST, port: int = DEFAULT_MARIADB_PORT
) -> dict[str, Any]:
    """Auto-detect if a local/addon MariaDB server (core-mariadb:3306) is reachable."""
    for candidate in (host, "127.0.0.1"):
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(candidate, int(port)), timeout=0.8
            )
            writer.close()
            await writer.wait_closed()
            return {"detected": True, "host": candidate, "port": int(port)}
        except Exception:  # noqa: BLE001
            continue
    return {"detected": False, "host": host, "port": int(port)}


async def async_test_mariadb_connection(
    hass: HomeAssistant,
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
) -> dict[str, Any]:
    """Test MariaDB connectivity and return status and table list."""
    cfg = {
        "host": host,
        "port": port,
        "database": database,
        "user": user,
        "password": password,
    }
    try:
        return await hass.async_add_executor_job(lambda: _test_connection_sync(cfg))
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "error": str(err)}


class HubStore:
    """Drop-in Store wrapper using MariaDB when enabled with local .storage fallback."""

    def __init__(self, hass: HomeAssistant, version: int, key: str) -> None:
        """Initialize local .storage Store and MariaDB key."""
        self.hass = hass
        self.key = key
        self._local: Store[Any] = Store(hass, version, key)

    async def async_load(self) -> Any:
        """Load data from MariaDB (if enabled) or Local SQLite DB, falling back to .storage."""
        cfg = get_hub_mariadb_config(self.hass)
        if cfg is not None:
            try:
                found, data = await self.hass.async_add_executor_job(
                    lambda: _kv_load_sync(cfg, self.key)
                )
                if found:
                    return data
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("MariaDB KV load failed for %s: %s", self.key, err)
        else:
            db_path = get_local_db_path(self.hass)
            if db_path:
                try:
                    found, data = await self.hass.async_add_executor_job(
                        lambda: local_kv_load_sync(db_path, self.key)
                    )
                    if found:
                        return data
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug(
                        "Local SQLite KV load failed for %s: %s", self.key, err
                    )

        local_data = await self._local.async_load()
        if local_data is not None:
            serialized = json.dumps(local_data, ensure_ascii=False)
            if cfg is not None:
                try:
                    await self.hass.async_add_executor_job(
                        lambda: _kv_save_sync(cfg, self.key, serialized)
                    )
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug(
                        "MariaDB KV backfill failed for %s: %s", self.key, err
                    )
            else:
                db_path = get_local_db_path(self.hass)
                if db_path:
                    try:
                        await self.hass.async_add_executor_job(
                            lambda: local_kv_save_sync(db_path, self.key, serialized)
                        )
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.debug(
                            "Local SQLite KV backfill failed for %s: %s", self.key, err
                        )
        return local_data

    async def async_save(self, data: Any) -> None:
        """Persist data to .storage and MariaDB or Local SQLite DB."""
        await self._local.async_save(data)
        cfg = get_hub_mariadb_config(self.hass)
        serialized = json.dumps(data, ensure_ascii=False)
        if cfg is not None:
            try:
                await self.hass.async_add_executor_job(
                    lambda: _kv_save_sync(cfg, self.key, serialized)
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("MariaDB KV save failed for %s: %s", self.key, err)
        else:
            db_path = get_local_db_path(self.hass)
            if db_path:
                try:
                    await self.hass.async_add_executor_job(
                        lambda: local_kv_save_sync(db_path, self.key, serialized)
                    )
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug(
                        "Local SQLite KV save failed for %s: %s", self.key, err
                    )

    async def async_remove(self) -> None:
        """Remove persisted data from .storage, Local SQLite DB, and MariaDB."""
        await self._local.async_remove()
        db_path = get_local_db_path(self.hass)
        if db_path:
            try:
                await self.hass.async_add_executor_job(
                    lambda: local_kv_remove_sync(db_path, self.key)
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Local SQLite KV remove failed for %s: %s", self.key, err)
        cfg = get_hub_mariadb_config(self.hass)
        if cfg is not None:
            try:
                await self.hass.async_add_executor_job(
                    lambda: _kv_remove_sync(cfg, self.key)
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("MariaDB KV remove failed for %s: %s", self.key, err)
