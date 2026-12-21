"""MariaDB persistence synchronization for the Wealth & Portfolio Hub."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant

from .analytics import (
    categorize_transaction,
    extract_counterparty_fallback,
    extract_payment_method,
    is_internal_transfer,
)

_LOGGER = logging.getLogger(__name__)

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS fints_snapshots (
        snapshot_date DATE PRIMARY KEY,
        net_worth DECIMAL(14,2) NOT NULL,
        total_cash DECIMAL(14,2) NOT NULL,
        total_depot DECIMAL(14,2) NOT NULL,
        etfs_total DECIMAL(14,2) NOT NULL,
        stocks_total DECIMAL(14,2) NOT NULL,
        crypto_total DECIMAL(14,2) NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS fints_positions (
        position_id VARCHAR(128) NOT NULL,
        broker VARCHAR(64) NOT NULL,
        isin VARCHAR(32) DEFAULT '',
        ticker VARCHAR(32) DEFAULT '',
        name VARCHAR(255) NOT NULL,
        asset_class VARCHAR(32) NOT NULL,
        quantity DECIMAL(18,6) NOT NULL,
        current_price DECIMAL(14,4) NOT NULL,
        market_value DECIMAL(14,2) NOT NULL,
        invested DECIMAL(14,2) NOT NULL,
        profit_loss DECIMAL(14,2) NOT NULL,
        profit_loss_percent DECIMAL(10,2) NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY (position_id, broker)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS fints_transactions (
        tx_id VARCHAR(64) PRIMARY KEY,
        account_id VARCHAR(128) NOT NULL,
        tx_date DATE NOT NULL,
        amount DECIMAL(14,2) NOT NULL,
        currency VARCHAR(8) NOT NULL,
        purpose TEXT,
        applicant_name VARCHAR(255) DEFAULT '',
        category VARCHAR(64) DEFAULT 'Other',
        is_internal TINYINT(1) DEFAULT 0,
        source VARCHAR(32) DEFAULT 'fints',
        payment_method VARCHAR(64) DEFAULT '',
        INDEX idx_tx_date (tx_date)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS fints_manual_accounts (
        account_id VARCHAR(64) PRIMARY KEY,
        name VARCHAR(128) NOT NULL,
        balance DECIMAL(14,2) NOT NULL,
        account_type VARCHAR(32) NOT NULL,
        currency VARCHAR(8) NOT NULL,
        iban VARCHAR(64) DEFAULT '',
        updated_at VARCHAR(64) DEFAULT ''
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS fints_category_rules (
        pattern VARCHAR(128) PRIMARY KEY,
        category VARCHAR(64) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS fints_budgets (
        category VARCHAR(64) PRIMARY KEY,
        monthly_limit DECIMAL(14,2) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS fints_kv_store (
        store_key VARCHAR(191) PRIMARY KEY,
        payload LONGTEXT NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS fints_exclusions (
        item_type VARCHAR(32) NOT NULL,
        item_id VARCHAR(128) NOT NULL,
        reason VARCHAR(128) DEFAULT '',
        status VARCHAR(32) NOT NULL DEFAULT 'excluded',
        payload_json LONGTEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY (item_type, item_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
)


def _sync_to_mariadb(
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
    portfolio: dict[str, Any],
    transactions: list[dict[str, Any]],
    own_ibans: set[str],
    own_names: set[str] | None = None,
    manual_accounts: dict[str, dict[str, Any]],
    category_rules: list[dict[str, str]],
    budgets: dict[str, float],
    asset_overrides: dict[str, str] | None = None,
    inflation_cache: dict[str, Any] | None = None,
    extra_kv: dict[str, Any] | None = None,
    exclusions: list[dict[str, Any]] | None = None,
    repaired_snapshots: dict[str, dict[str, Any]] | None = None,
    retention_days: int = 0,
    record_today_snapshot: bool = True,
) -> None:
    """Synchronize hub data to MariaDB (runs in executor)."""
    import pymysql

    conn = pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        charset="utf8mb4",
        connect_timeout=8,
        autocommit=False,
    )
    try:
        with conn.cursor() as cur:
            for stmt in SCHEMA_STATEMENTS:
                cur.execute(stmt)

            today = datetime.now(UTC).strftime("%Y-%m-%d")
            if record_today_snapshot:
                cur.execute(
                    """
                    INSERT INTO fints_snapshots
                        (snapshot_date, net_worth, total_cash, total_depot, etfs_total, stocks_total, crypto_total)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        net_worth=VALUES(net_worth), total_cash=VALUES(total_cash),
                        total_depot=VALUES(total_depot), etfs_total=VALUES(etfs_total),
                        stocks_total=VALUES(stocks_total), crypto_total=VALUES(crypto_total)
                    """,
                    (
                        today,
                        portfolio["total_net_worth"],
                        portfolio["total_cash"],
                        portfolio["total_depot"],
                        portfolio["etfs_total"],
                        portfolio["stocks_total"],
                        portfolio["crypto_total"],
                    ),
                )

            cur.execute("DELETE FROM fints_positions")
            pos_rows = [
                (
                    str(p.get("id") or p.get("name") or "")[:128],
                    str(p.get("broker") or "")[:64],
                    str(p.get("isin") or "")[:32],
                    str(p.get("ticker") or "")[:32],
                    str(p.get("name") or "Unknown")[:255],
                    str(p.get("asset_class") or "stock")[:32],
                    float(p.get("quantity") or 0.0),
                    float(p.get("current_price") or 0.0),
                    float(p.get("market_value") or 0.0),
                    float(p.get("invested") or 0.0),
                    float(p.get("profit_loss") or 0.0),
                    float(p.get("profit_loss_percent") or 0.0),
                )
                for p in portfolio.get("all_positions", [])
            ]
            if pos_rows:
                cur.executemany(
                    """
                    INSERT INTO fints_positions
                        (position_id, broker, isin, ticker, name, asset_class,
                         quantity, current_price, market_value, invested, profit_loss, profit_loss_percent)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        quantity=VALUES(quantity), current_price=VALUES(current_price),
                        market_value=VALUES(market_value), invested=VALUES(invested),
                        profit_loss=VALUES(profit_loss), profit_loss_percent=VALUES(profit_loss_percent)
                    """,
                    pos_rows,
                )

            tx_rows = [
                (
                    str(tx.get("id") or "")[:64],
                    str(tx.get("account_id") or "")[:128],
                    str(tx.get("date") or today)[:10],
                    float(tx.get("amount") or 0.0),
                    str(tx.get("currency") or "EUR")[:8],
                    str(tx.get("purpose") or ""),
                    (
                        extract_counterparty_fallback(tx)
                        or str(tx.get("applicant_name") or "")
                    )[:255],
                    categorize_transaction(tx, category_rules)[:64],
                    1 if is_internal_transfer(tx, own_ibans, own_names) else 0,
                    str(tx.get("source") or "fints")[:32],
                    extract_payment_method(tx)[:64],
                )
                for tx in transactions
                if tx.get("id") and tx.get("date")
            ]
            cur.execute("SHOW COLUMNS FROM fints_transactions LIKE 'payment_method'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE fints_transactions ADD COLUMN payment_method VARCHAR(64) DEFAULT ''"
                )
            for i in range(0, len(tx_rows), 1000):
                cur.executemany(
                    """
                    INSERT INTO fints_transactions
                        (tx_id, account_id, tx_date, amount, currency, purpose,
                         applicant_name, category, is_internal, source, payment_method)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        applicant_name=VALUES(applicant_name),
                        category=VALUES(category),
                        is_internal=VALUES(is_internal),
                        payment_method=VALUES(payment_method)
                    """,
                    tx_rows[i : i + 1000],
                )

            if retention_days > 0:
                cur.execute(
                    "DELETE FROM fints_transactions WHERE tx_date < DATE_SUB(CURDATE(), INTERVAL %s DAY)",
                    (int(retention_days),),
                )
                cur.execute(
                    "DELETE FROM fints_snapshots WHERE snapshot_date < DATE_SUB(CURDATE(), INTERVAL %s DAY)",
                    (int(retention_days),),
                )

            cur.execute("DELETE FROM fints_manual_accounts")
            if manual_accounts:
                cur.executemany(
                    """
                    INSERT INTO fints_manual_accounts
                        (account_id, name, balance, account_type, currency, iban, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            aid[:64],
                            str(acc.get("name") or aid)[:128],
                            float(acc.get("balance") or 0.0),
                            str(acc.get("type") or "cash")[:32],
                            str(acc.get("currency") or "EUR")[:8],
                            str(acc.get("iban") or "")[:64],
                            str(acc.get("updated_at") or "")[:64],
                        )
                        for aid, acc in manual_accounts.items()
                    ],
                )

            cur.execute("DELETE FROM fints_category_rules")
            if category_rules:
                cur.executemany(
                    "INSERT INTO fints_category_rules (pattern, category) VALUES (%s, %s)",
                    [
                        (
                            str(r.get("pattern") or "")[:128],
                            str(r.get("category") or "")[:64],
                        )
                        for r in category_rules
                        if r.get("pattern") and r.get("category")
                    ],
                )

            cur.execute("DELETE FROM fints_budgets")
            if budgets:
                cur.executemany(
                    "INSERT INTO fints_budgets (category, monthly_limit) VALUES (%s, %s)",
                    [(str(k)[:64], float(v)) for k, v in budgets.items()],
                )

            meta_payload = json.dumps(
                {
                    "asset_overrides": asset_overrides or {},
                    "inflation_cache": inflation_cache or {},
                },
                ensure_ascii=False,
            )
            cur.execute(
                """
                INSERT INTO fints_kv_store (store_key, payload)
                VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE payload = VALUES(payload)
                """,
                ("history:meta", meta_payload),
            )

            # Upsert any repaired historical snapshots so MariaDB stays consistent with quarantine repairs
            if repaired_snapshots:
                snap_rows = [
                    (
                        str(s_dt)[:10],
                        float(
                            s_val.get("net_worth")
                            or s_val.get("total_net_worth")
                            or 0.0
                        ),
                        float(s_val.get("total_cash") or 0.0),
                        float(s_val.get("total_depot") or 0.0),
                        float(s_val.get("etfs_total") or 0.0),
                        float(s_val.get("stocks_total") or 0.0),
                        float(s_val.get("crypto_total") or 0.0),
                    )
                    for s_dt, s_val in repaired_snapshots.items()
                    if isinstance(s_val, dict) and s_val.get("interpolated")
                ]
                if snap_rows:
                    cur.executemany(
                        """
                        INSERT INTO fints_snapshots
                            (snapshot_date, net_worth, total_cash, total_depot, etfs_total, stocks_total, crypto_total)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            net_worth=VALUES(net_worth), total_cash=VALUES(total_cash),
                            total_depot=VALUES(total_depot), etfs_total=VALUES(etfs_total),
                            stocks_total=VALUES(stocks_total), crypto_total=VALUES(crypto_total)
                        """,
                        snap_rows,
                    )

            # Persist full Hub SSoT blobs (LKG cache, AI insights, quarantine queue, goals, recurring, tags)
            for kv_key, kv_val in (extra_kv or {}).items():
                if kv_val is None:
                    continue
                cur.execute(
                    """
                    INSERT INTO fints_kv_store (store_key, payload)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE payload = VALUES(payload)
                    """,
                    (f"hub:{kv_key}"[:191], json.dumps(kv_val, ensure_ascii=False)),
                )

            if exclusions is not None:
                cur.execute("DELETE FROM fints_exclusions")
                if exclusions:
                    cur.executemany(
                        """
                        INSERT INTO fints_exclusions
                            (item_type, item_id, reason, status, payload_json)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        [
                            (
                                str(ex.get("item_type") or "tx")[:32],
                                str(ex.get("item_id") or "")[:128],
                                str(ex.get("reason") or "")[:128],
                                str(ex.get("status") or "excluded")[:32],
                                json.dumps(ex.get("payload") or {}, ensure_ascii=False),
                            )
                            for ex in exclusions
                            if ex.get("item_id")
                        ],
                    )

        conn.commit()
    finally:
        conn.close()


async def async_sync_mariadb(
    hass: HomeAssistant,
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
    portfolio: dict[str, Any],
    transactions: list[dict[str, Any]],
    own_ibans: set[str],
    own_names: set[str] | None = None,
    manual_accounts: dict[str, dict[str, Any]],
    category_rules: list[dict[str, str]],
    budgets: dict[str, float],
    asset_overrides: dict[str, str] | None = None,
    inflation_cache: dict[str, Any] | None = None,
    extra_kv: dict[str, Any] | None = None,
    exclusions: list[dict[str, Any]] | None = None,
    repaired_snapshots: dict[str, dict[str, Any]] | None = None,
    retention_days: int = 0,
    record_today_snapshot: bool = True,
) -> bool:
    """Sync Wealth & Portfolio Hub data to MariaDB without blocking the event loop."""
    if not host or not database or not user:
        return False
    try:
        await hass.async_add_executor_job(
            lambda: _sync_to_mariadb(
                host=host,
                port=port,
                database=database,
                user=user,
                password=password,
                portfolio=portfolio,
                transactions=transactions,
                own_ibans=own_ibans,
                own_names=own_names,
                manual_accounts=manual_accounts,
                category_rules=category_rules,
                budgets=budgets,
                asset_overrides=asset_overrides,
                inflation_cache=inflation_cache,
                extra_kv=extra_kv,
                exclusions=exclusions,
                repaired_snapshots=repaired_snapshots,
                retention_days=retention_days,
                record_today_snapshot=record_today_snapshot,
            )
        )
        return True
    except Exception as err:
        _LOGGER.warning("MariaDB sync failed (%s:%s/%s): %s", host, port, database, err)
        return False


def _load_history_from_mariadb_sync(
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
) -> dict[str, Any]:
    import pymysql

    conn = pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        charset="utf8mb4",
        connect_timeout=5,
        autocommit=True,
    )
    try:
        out: dict[str, Any] = {
            "transactions": {},
            "snapshots": {},
            "manual_accounts": {},
            "category_rules": [],
            "budgets": {},
            "asset_overrides": {},
        }
        with conn.cursor() as cur:
            for stmt in SCHEMA_STATEMENTS:
                cur.execute(stmt)
            cur.execute("SHOW COLUMNS FROM fints_transactions LIKE 'payment_method'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE fints_transactions ADD COLUMN payment_method VARCHAR(64) DEFAULT ''"
                )

            cur.execute(
                "SELECT tx_id, account_id, tx_date, amount, currency, purpose, applicant_name, category, source, payment_method FROM fints_transactions"
            )
            for row in cur.fetchall():
                tx_id = str(row[0])
                out["transactions"][tx_id] = {
                    "id": tx_id,
                    "account_id": str(row[1]),
                    "date": str(row[2])[:10],
                    "amount": float(row[3]),
                    "currency": str(row[4] or "EUR"),
                    "purpose": str(row[5] or ""),
                    "applicant_name": str(row[6] or ""),
                    "category": str(row[7] or "Other"),
                    "source": str(row[8] or "fints"),
                    "payment_method": str(row[9] or "") if len(row) > 9 else "",
                }

            cur.execute(
                "SELECT snapshot_date, net_worth, total_cash, total_depot, etfs_total, stocks_total, crypto_total FROM fints_snapshots"
            )
            for row in cur.fetchall():
                dt_str = str(row[0])[:10]
                out["snapshots"][dt_str] = {
                    "date": dt_str,
                    "net_worth": float(row[1]),
                    "total_net_worth": float(row[1]),
                    "total_cash": float(row[2]),
                    "total_depot": float(row[3]),
                    "etfs_total": float(row[4]),
                    "stocks_total": float(row[5]),
                    "crypto_total": float(row[6]),
                }

            cur.execute(
                "SELECT account_id, name, balance, account_type, currency, iban, updated_at FROM fints_manual_accounts"
            )
            for row in cur.fetchall():
                aid = str(row[0])
                out["manual_accounts"][aid] = {
                    "id": aid,
                    "name": str(row[1]),
                    "balance": float(row[2]),
                    "type": str(row[3]),
                    "currency": str(row[4]),
                    "iban": str(row[5] or ""),
                    "updated_at": str(row[6] or ""),
                }

            cur.execute("SELECT pattern, category FROM fints_category_rules")
            out["category_rules"] = [
                {"pattern": str(r[0]), "category": str(r[1])} for r in cur.fetchall()
            ]

            cur.execute("SELECT category, monthly_limit FROM fints_budgets")
            out["budgets"] = {str(r[0]): float(r[1]) for r in cur.fetchall()}

            cur.execute(
                "SELECT payload FROM fints_kv_store WHERE store_key = %s",
                ("history:meta",),
            )
            meta_row = cur.fetchone()
            if meta_row and meta_row[0]:
                meta = json.loads(meta_row[0])
                if isinstance(meta.get("asset_overrides"), dict):
                    out["asset_overrides"] = meta["asset_overrides"]
                if isinstance(meta.get("inflation_cache"), dict):
                    out["inflation_cache"] = meta["inflation_cache"]

            cur.execute(
                "SELECT store_key, payload FROM fints_kv_store WHERE store_key LIKE 'hub:%'"
            )
            for k_row in cur.fetchall():
                short_key = str(k_row[0])[4:]
                if k_row[1]:
                    out[short_key] = json.loads(k_row[1])

            cur.execute(
                "SELECT item_type, item_id, reason, status, payload_json FROM fints_exclusions"
            )
            out["exclusions"] = [
                {
                    "item_type": str(r[0]),
                    "item_id": str(r[1]),
                    "reason": str(r[2] or ""),
                    "status": str(r[3] or "excluded"),
                    "payload": json.loads(r[4]) if r[4] else {},
                }
                for r in cur.fetchall()
            ]
        return out
    finally:
        conn.close()


async def async_load_history_from_mariadb(
    hass: HomeAssistant,
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
) -> dict[str, Any] | None:
    """Hydrate history store data from MariaDB without blocking the event loop."""
    if not host or not database or not user:
        return None
    try:
        return await hass.async_add_executor_job(
            lambda: _load_history_from_mariadb_sync(
                host=host,
                port=port,
                database=database,
                user=user,
                password=password,
            )
        )
    except Exception as err:
        _LOGGER.debug(
            "MariaDB history load skipped (%s:%s/%s): %s", host, port, database, err
        )
        return None
