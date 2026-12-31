"""MariaDB schema DDL and history loader helpers."""

from __future__ import annotations

import json
from typing import Any

from .db_helpers import apply_tx_metadata

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS fints_snapshots (
        snapshot_date DATE PRIMARY KEY,
        net_worth DECIMAL(14,2) NOT NULL,
        total_cash DECIMAL(14,2) NOT NULL,
        total_depot DECIMAL(14,2) NOT NULL,
        etfs_total DECIMAL(14,2) DEFAULT NULL,
        stocks_total DECIMAL(14,2) DEFAULT NULL,
        crypto_total DECIMAL(14,2) DEFAULT NULL,
        etc_total DECIMAL(14,2) DEFAULT NULL,
        snapshot_source VARCHAR(32) DEFAULT '',
        backfilled TINYINT(1) DEFAULT 0,
        interpolated TINYINT(1) DEFAULT 0,
        outlier_reason VARCHAR(64) DEFAULT '',
        incomplete TINYINT(1) DEFAULT 0,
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
        metadata_json LONGTEXT,
        INDEX idx_tx_date (tx_date),
        INDEX idx_tx_source (source),
        INDEX idx_tx_account (account_id)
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
        interest_rate DECIMAL(10,4) DEFAULT NULL,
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


def ensure_snapshot_columns(cur: Any) -> None:
    """Ensure fints_snapshots has nullable asset-class columns, etc_total, and quality metadata."""
    for col in ("etfs_total", "stocks_total", "crypto_total"):
        cur.execute(f"SHOW COLUMNS FROM fints_snapshots LIKE '{col}'")
        row = cur.fetchone()
        if row and len(row) >= 3 and str(row[2]).upper() == "NO":
            cur.execute(
                f"ALTER TABLE fints_snapshots MODIFY COLUMN {col} DECIMAL(14,2) DEFAULT NULL"
            )
    for col, ddl in (
        ("etc_total", "DECIMAL(14,2) DEFAULT NULL"),
        ("snapshot_source", "VARCHAR(32) DEFAULT ''"),
        ("backfilled", "TINYINT(1) DEFAULT 0"),
        ("interpolated", "TINYINT(1) DEFAULT 0"),
        ("outlier_reason", "VARCHAR(64) DEFAULT ''"),
        ("incomplete", "TINYINT(1) DEFAULT 0"),
    ):
        cur.execute(f"SHOW COLUMNS FROM fints_snapshots LIKE '{col}'")
        if not cur.fetchone():
            cur.execute(f"ALTER TABLE fints_snapshots ADD COLUMN {col} {ddl}")
    for tbl, col, ddl in (
        ("fints_transactions", "payment_method", "VARCHAR(64) DEFAULT ''"),
        ("fints_transactions", "metadata_json", "LONGTEXT"),
        ("fints_manual_accounts", "interest_rate", "DECIMAL(10,4) DEFAULT NULL"),
    ):
        cur.execute(f"SHOW COLUMNS FROM {tbl} LIKE '{col}'")
        if not cur.fetchone():
            cur.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {ddl}")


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
            ensure_snapshot_columns(cur)

            cur.execute(
                "SELECT tx_id, account_id, tx_date, amount, currency, purpose, applicant_name, category, is_internal, source, payment_method, metadata_json FROM fints_transactions"
            )
            for row in cur.fetchall():
                tx_id = str(row[0])
                tx_item: dict[str, Any] = {
                    "id": tx_id,
                    "tx_id": tx_id,
                    "account_id": str(row[1]),
                    "date": str(row[2])[:10],
                    "amount": float(row[3]),
                    "currency": str(row[4] or "EUR"),
                    "purpose": str(row[5] or ""),
                    "applicant_name": str(row[6] or ""),
                    "category": str(row[7] or "Other"),
                    "is_internal": bool(row[8]),
                    "source": str(row[9] or "fints"),
                    "payment_method": str(row[10] or "") if len(row) > 10 else "",
                }
                out["transactions"][tx_id] = apply_tx_metadata(
                    tx_item, row[11] if len(row) > 11 else ""
                )

            cur.execute(
                "SELECT snapshot_date, net_worth, total_cash, total_depot, etfs_total, stocks_total, crypto_total, etc_total, snapshot_source, backfilled, interpolated, outlier_reason, incomplete FROM fints_snapshots"
            )
            for row in cur.fetchall():
                dt_str = str(row[0])[:10]
                out["snapshots"][dt_str] = {
                    "date": dt_str,
                    "net_worth": float(row[1]),
                    "total_net_worth": float(row[1]),
                    "total_cash": float(row[2]),
                    "total_depot": float(row[3]),
                    "etfs_total": None if row[4] is None else float(row[4]),
                    "stocks_total": None if row[5] is None else float(row[5]),
                    "crypto_total": None if row[6] is None else float(row[6]),
                    "etc_total": None if row[7] is None else float(row[7]),
                    "source": str(row[8] or ""),
                    "backfilled": bool(row[9]),
                    "interpolated": bool(row[10]),
                    **({"outlier_reason": str(row[11])} if row[11] else {}),
                    **({"incomplete": True} if len(row) > 12 and row[12] else {}),
                }

            cur.execute(
                "SELECT account_id, name, balance, account_type, currency, iban, interest_rate, updated_at FROM fints_manual_accounts"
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
                    "updated_at": str(row[7] or ""),
                    **({"interest_rate": float(row[6])} if row[6] is not None else {}),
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
