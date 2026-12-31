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
from .db_helpers import MANAGED_TX_SOURCES, safe_float_or_none, serialize_tx_metadata
from .mariadb_schema import (
    SCHEMA_STATEMENTS,
    _load_history_from_mariadb_sync,
    ensure_snapshot_columns,
)

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "SCHEMA_STATEMENTS",
    "_load_history_from_mariadb_sync",
    "_sync_to_mariadb",
    "async_load_history_from_mariadb",
    "async_sync_mariadb",
]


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
            ensure_snapshot_columns(cur)

            today = datetime.now(UTC).strftime("%Y-%m-%d")
            if record_today_snapshot:
                cur.execute(
                    """
                    INSERT INTO fints_snapshots
                        (snapshot_date, net_worth, total_cash, total_depot, etfs_total, stocks_total, crypto_total, etc_total, snapshot_source, backfilled, interpolated, outlier_reason)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'live', 0, 0, '')
                    ON DUPLICATE KEY UPDATE
                        net_worth=VALUES(net_worth), total_cash=VALUES(total_cash),
                        total_depot=VALUES(total_depot), etfs_total=VALUES(etfs_total),
                        stocks_total=VALUES(stocks_total), crypto_total=VALUES(crypto_total),
                        etc_total=VALUES(etc_total), snapshot_source='live',
                        backfilled=0, interpolated=0, outlier_reason=''
                    """,
                    (
                        today,
                        portfolio["total_net_worth"],
                        portfolio["total_cash"],
                        portfolio["total_depot"],
                        portfolio["etfs_total"],
                        portfolio["stocks_total"],
                        portfolio["crypto_total"],
                        portfolio.get("etc_total", 0.0),
                    ),
                )

            all_pos = portfolio.get("all_positions", [])
            if record_today_snapshot or all_pos:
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
                    1 if (tx.get("is_internal") or is_internal_transfer(tx, own_ibans, own_names)) else 0,
                    str(tx.get("source") or "fints")[:32],
                    extract_payment_method(tx)[:64],
                    serialize_tx_metadata(tx),
                )
                for tx in transactions
                if tx.get("id") and tx.get("date")
            ]
            for i in range(0, len(tx_rows), 1000):
                cur.executemany(
                    """
                    INSERT INTO fints_transactions
                        (tx_id, account_id, tx_date, amount, currency, purpose,
                         applicant_name, category, is_internal, source, payment_method, metadata_json)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        account_id=VALUES(account_id), tx_date=VALUES(tx_date),
                        amount=VALUES(amount), currency=VALUES(currency),
                        purpose=VALUES(purpose), applicant_name=VALUES(applicant_name),
                        category=VALUES(category), is_internal=VALUES(is_internal),
                        payment_method=VALUES(payment_method), metadata_json=VALUES(metadata_json)
                    """,
                    tx_rows[i : i + 1000],
                )

            for managed_src in MANAGED_TX_SOURCES:
                keep_ids = {
                    str(tx.get("id") or "")[:64]
                    for tx in transactions
                    if tx.get("id")
                    and tx.get("date")
                    and str(tx.get("source") or "") == managed_src
                }
                if not keep_ids:
                    cur.execute(
                        "DELETE FROM fints_transactions WHERE source = %s",
                        (managed_src,),
                    )
                else:
                    cur.execute(
                        "SELECT tx_id FROM fints_transactions WHERE source = %s",
                        (managed_src,),
                    )
                    stale_ids = [
                        str(r[0]) for r in cur.fetchall() if str(r[0]) not in keep_ids
                    ]
                    for i in range(0, len(stale_ids), 500):
                        chunk = stale_ids[i : i + 500]
                        placeholders = ",".join(["%s"] * len(chunk))
                        cur.execute(
                            f"DELETE FROM fints_transactions WHERE source = %s AND tx_id IN ({placeholders})",
                            (managed_src, *chunk),
                        )

            cur.execute("DELETE FROM fints_manual_accounts")
            if manual_accounts:
                cur.executemany(
                    """
                    INSERT INTO fints_manual_accounts
                        (account_id, name, balance, account_type, currency, iban, interest_rate, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            aid[:64],
                            str(acc.get("name") or aid)[:128],
                            float(acc.get("balance") or 0.0),
                            str(acc.get("type") or "cash")[:32],
                            str(acc.get("currency") or "EUR")[:8],
                            str(acc.get("iban") or "")[:64],
                            safe_float_or_none(acc.get("interest_rate")),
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

            # Upsert any repaired/migrated historical snapshots so MariaDB stays consistent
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
                        None
                        if s_val.get("etfs_total") is None
                        else float(s_val["etfs_total"]),
                        None
                        if s_val.get("stocks_total") is None
                        else float(s_val["stocks_total"]),
                        None
                        if s_val.get("crypto_total") is None
                        else float(s_val["crypto_total"]),
                        None
                        if s_val.get("etc_total") is None
                        else float(s_val["etc_total"]),
                        str(s_val.get("source") or "")[:32],
                        1 if s_val.get("backfilled") else 0,
                        1 if s_val.get("interpolated") else 0,
                        str(s_val.get("outlier_reason") or "")[:64],
                        1 if s_val.get("incomplete") else 0,
                    )
                    for s_dt, s_val in repaired_snapshots.items()
                    if isinstance(s_val, dict)
                ]
                if snap_rows:
                    for i in range(0, len(snap_rows), 500):
                        cur.executemany(
                            """
                            INSERT INTO fints_snapshots
                                (snapshot_date, net_worth, total_cash, total_depot, etfs_total, stocks_total, crypto_total, etc_total, snapshot_source, backfilled, interpolated, outlier_reason, incomplete)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            ON DUPLICATE KEY UPDATE
                                net_worth=VALUES(net_worth), total_cash=VALUES(total_cash),
                                total_depot=VALUES(total_depot), etfs_total=VALUES(etfs_total),
                                stocks_total=VALUES(stocks_total), crypto_total=VALUES(crypto_total),
                                etc_total=VALUES(etc_total), snapshot_source=VALUES(snapshot_source),
                                backfilled=VALUES(backfilled), interpolated=VALUES(interpolated),
                                outlier_reason=VALUES(outlier_reason), incomplete=VALUES(incomplete)
                            """,
                            snap_rows[i : i + 500],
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
