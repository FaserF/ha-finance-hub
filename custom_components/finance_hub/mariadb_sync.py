"""MariaDB persistence synchronization for the Wealth & Portfolio Hub."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant

from .analytics import categorize_transaction, is_internal_transfer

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
                    str(tx.get("applicant_name") or "")[:255],
                    categorize_transaction(tx, category_rules)[:64],
                    1 if is_internal_transfer(tx, own_ibans, own_names) else 0,
                    str(tx.get("source") or "fints")[:32],
                )
                for tx in transactions[:2000]
                if tx.get("id") and tx.get("date")
            ]
            if tx_rows:
                cur.executemany(
                    """
                    INSERT INTO fints_transactions
                        (tx_id, account_id, tx_date, amount, currency, purpose,
                         applicant_name, category, is_internal, source)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        category=VALUES(category), is_internal=VALUES(is_internal)
                    """,
                    tx_rows,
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
            )
        )
        return True
    except Exception as err:
        _LOGGER.warning("MariaDB sync failed (%s:%s/%s): %s", host, port, database, err)
        return False
