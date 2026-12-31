"""Local SQLite persistence backend (default when MariaDB is not configured)."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .analytics import (
    categorize_transaction,
    extract_counterparty_fallback,
    extract_payment_method,
    is_internal_transfer,
)
from .db_helpers import (
    MANAGED_TX_SOURCES,
    apply_tx_metadata,
    safe_float_or_none,
    serialize_tx_metadata,
)

_LOGGER = logging.getLogger(__name__)
_INITIALIZED_DBS: set[str] = set()

SQLITE_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS fints_snapshots (snapshot_date TEXT PRIMARY KEY, net_worth REAL NOT NULL, total_cash REAL NOT NULL, total_depot REAL NOT NULL, etfs_total REAL DEFAULT NULL, stocks_total REAL DEFAULT NULL, crypto_total REAL DEFAULT NULL, etc_total REAL DEFAULT NULL, snapshot_source TEXT DEFAULT '', backfilled INTEGER DEFAULT 0, interpolated INTEGER DEFAULT 0, outlier_reason TEXT DEFAULT '', incomplete INTEGER DEFAULT 0, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE IF NOT EXISTS fints_positions (position_id TEXT NOT NULL, broker TEXT NOT NULL, isin TEXT DEFAULT '', ticker TEXT DEFAULT '', name TEXT NOT NULL, asset_class TEXT NOT NULL, quantity REAL NOT NULL, current_price REAL NOT NULL, market_value REAL NOT NULL, invested REAL NOT NULL, profit_loss REAL NOT NULL, profit_loss_percent REAL NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (position_id, broker))",
    "CREATE TABLE IF NOT EXISTS fints_transactions (tx_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, tx_date TEXT NOT NULL, amount REAL NOT NULL, currency TEXT NOT NULL, purpose TEXT, applicant_name TEXT DEFAULT '', category TEXT DEFAULT 'Other', is_internal INTEGER DEFAULT 0, source TEXT DEFAULT 'fints', payment_method TEXT DEFAULT '', metadata_json TEXT DEFAULT '')",
    "CREATE INDEX IF NOT EXISTS idx_tx_date ON fints_transactions (tx_date)",
    "CREATE INDEX IF NOT EXISTS idx_tx_source ON fints_transactions (source)",
    "CREATE INDEX IF NOT EXISTS idx_tx_account ON fints_transactions (account_id)",
    "CREATE TABLE IF NOT EXISTS fints_manual_accounts (account_id TEXT PRIMARY KEY, name TEXT NOT NULL, balance REAL NOT NULL, account_type TEXT NOT NULL, currency TEXT NOT NULL, iban TEXT DEFAULT '', interest_rate REAL DEFAULT NULL, updated_at TEXT DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS fints_category_rules (pattern TEXT PRIMARY KEY, category TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS fints_budgets (category TEXT PRIMARY KEY, monthly_limit REAL NOT NULL)",
    "CREATE TABLE IF NOT EXISTS fints_kv_store (store_key TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE IF NOT EXISTS fints_exclusions (item_type TEXT NOT NULL, item_id TEXT NOT NULL, reason TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'excluded', payload_json TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (item_type, item_id))",
)


def get_local_db_path(hass: HomeAssistant) -> str | None:
    """Return path to local SQLite DB in HA .storage, or None if mocked/unavailable."""
    cfg = getattr(hass, "config", None)
    path_fn = getattr(cfg, "path", None)
    if not callable(path_fn):
        return None
    raw = path_fn(".storage", "finance_hub.db")
    if not isinstance(raw, str) or not raw:
        return None
    return raw


def _open_sqlite(db_path: str) -> sqlite3.Connection:
    parent = os.path.dirname(db_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.execute("PRAGMA busy_timeout=5000")
    if db_path not in _INITIALIZED_DBS or not os.path.exists(db_path):
        conn.execute("PRAGMA journal_mode=WAL")
        for stmt in SQLITE_SCHEMA:
            conn.execute(stmt)
        for tbl, additions in (
            ("fints_transactions", (("payment_method", "TEXT DEFAULT ''"), ("metadata_json", "TEXT DEFAULT ''"))),
            ("fints_manual_accounts", (("interest_rate", "REAL DEFAULT NULL"),)),
            ("fints_snapshots", (("etc_total", "REAL DEFAULT NULL"), ("snapshot_source", "TEXT DEFAULT ''"), ("backfilled", "INTEGER DEFAULT 0"), ("interpolated", "INTEGER DEFAULT 0"), ("outlier_reason", "TEXT DEFAULT ''"), ("incomplete", "INTEGER DEFAULT 0"))),
        ):
            existing = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({tbl})")}
            for col, ddl in additions:
                if col not in existing:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {ddl}")
        conn.commit()
        _INITIALIZED_DBS.add(db_path)
    return conn


def local_kv_load_sync(db_path: str, key: str) -> tuple[bool, Any]:
    """Load JSON payload from local SQLite KV table."""
    conn = _open_sqlite(db_path)
    try:
        row = conn.execute(
            "SELECT payload FROM fints_kv_store WHERE store_key = ?",
            (key[:191],),
        ).fetchone()
        if row and row[0]:
            return True, json.loads(row[0])
        return False, None
    finally:
        conn.close()


def local_kv_save_sync(db_path: str, key: str, payload: str) -> None:
    """Upsert JSON payload into local SQLite KV table."""
    conn = _open_sqlite(db_path)
    try:
        conn.execute(
            """
            INSERT INTO fints_kv_store (store_key, payload, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(store_key) DO UPDATE SET
                payload = excluded.payload,
                updated_at = CURRENT_TIMESTAMP
            """,
            (key[:191], payload),
        )
        conn.commit()
    finally:
        conn.close()


def local_kv_remove_sync(db_path: str, key: str) -> None:
    """Remove key from local SQLite KV table."""
    conn = _open_sqlite(db_path)
    try:
        conn.execute("DELETE FROM fints_kv_store WHERE store_key = ?", (key[:191],))
        conn.commit()
    finally:
        conn.close()


def _sync_local_history_sync(
    *,
    db_path: str,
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
    conn = _open_sqlite(db_path)
    try:
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        if record_today_snapshot:
            conn.execute(
                """
                INSERT INTO fints_snapshots
                    (snapshot_date, net_worth, total_cash, total_depot, etfs_total, stocks_total, crypto_total, etc_total, snapshot_source, backfilled, interpolated, outlier_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'live', 0, 0, '')
                ON CONFLICT(snapshot_date) DO UPDATE SET
                    net_worth=excluded.net_worth, total_cash=excluded.total_cash,
                    total_depot=excluded.total_depot, etfs_total=excluded.etfs_total,
                    stocks_total=excluded.stocks_total, crypto_total=excluded.crypto_total,
                    etc_total=excluded.etc_total, snapshot_source='live',
                    backfilled=0, interpolated=0, outlier_reason=''
                """,
                (
                    today,
                    float(portfolio.get("total_net_worth") or 0.0),
                    float(portfolio.get("total_cash") or 0.0),
                    float(portfolio.get("total_depot") or 0.0),
                    float(portfolio.get("etfs_total") or 0.0),
                    float(portfolio.get("stocks_total") or 0.0),
                    float(portfolio.get("crypto_total") or 0.0),
                    float(portfolio.get("etc_total") or 0.0),
                ),
            )
        if repaired_snapshots:
            s_rows = [
                (
                    str(s_dt)[:10],
                    float(s.get("net_worth") or s.get("total_net_worth") or 0.0),
                    float(s.get("total_cash") or 0.0),
                    float(s.get("total_depot") or 0.0),
                    None if s.get("etfs_total") is None else float(s["etfs_total"]),
                    None if s.get("stocks_total") is None else float(s["stocks_total"]),
                    None if s.get("crypto_total") is None else float(s["crypto_total"]),
                    None if s.get("etc_total") is None else float(s["etc_total"]),
                    str(s.get("source") or "")[:32],
                    1 if s.get("backfilled") else 0,
                    1 if s.get("interpolated") else 0,
                    str(s.get("outlier_reason") or "")[:64],
                    1 if s.get("incomplete") else 0,
                )
                for s_dt, s in repaired_snapshots.items()
                if isinstance(s, dict)
            ]
            if s_rows:
                conn.executemany(
                    "INSERT INTO fints_snapshots (snapshot_date, net_worth, total_cash, total_depot, etfs_total, stocks_total, crypto_total, etc_total, snapshot_source, backfilled, interpolated, outlier_reason, incomplete) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(snapshot_date) DO UPDATE SET net_worth=excluded.net_worth, total_cash=excluded.total_cash, total_depot=excluded.total_depot, etfs_total=excluded.etfs_total, stocks_total=excluded.stocks_total, crypto_total=excluded.crypto_total, etc_total=excluded.etc_total, snapshot_source=excluded.snapshot_source, backfilled=excluded.backfilled, interpolated=excluded.interpolated, outlier_reason=excluded.outlier_reason, incomplete=excluded.incomplete",
                    s_rows,
                )

        all_pos = portfolio.get("all_positions", [])
        if record_today_snapshot or all_pos:
            conn.execute("DELETE FROM fints_positions")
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
            conn.executemany(
                """
                INSERT INTO fints_positions
                    (position_id, broker, isin, ticker, name, asset_class,
                     quantity, current_price, market_value, invested, profit_loss, profit_loss_percent)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(position_id, broker) DO UPDATE SET
                    quantity=excluded.quantity, current_price=excluded.current_price,
                    market_value=excluded.market_value, invested=excluded.invested,
                    profit_loss=excluded.profit_loss, profit_loss_percent=excluded.profit_loss_percent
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
                (extract_counterparty_fallback(tx) or str(tx.get("applicant_name") or ""))[:255],
                categorize_transaction(tx, category_rules)[:64],
                1 if (tx.get("is_internal") or is_internal_transfer(tx, own_ibans, own_names)) else 0,
                str(tx.get("source") or "fints")[:32],
                extract_payment_method(tx)[:64],
                serialize_tx_metadata(tx),
            )
            for tx in transactions
            if tx.get("id") and tx.get("date")
        ]
        if tx_rows:
            conn.executemany(
                "INSERT INTO fints_transactions (tx_id, account_id, tx_date, amount, currency, purpose, applicant_name, category, is_internal, source, payment_method, metadata_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(tx_id) DO UPDATE SET account_id=excluded.account_id, tx_date=excluded.tx_date, amount=excluded.amount, currency=excluded.currency, purpose=excluded.purpose, applicant_name=excluded.applicant_name, category=excluded.category, is_internal=excluded.is_internal, payment_method=excluded.payment_method, metadata_json=excluded.metadata_json",
                tx_rows,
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
                conn.execute(
                    "DELETE FROM fints_transactions WHERE source = ?",
                    (managed_src,),
                )
            else:
                existing_rows = conn.execute(
                    "SELECT tx_id FROM fints_transactions WHERE source = ?",
                    (managed_src,),
                ).fetchall()
                stale_ids = [
                    str(r[0]) for r in existing_rows if str(r[0]) not in keep_ids
                ]
                for i in range(0, len(stale_ids), 500):
                    chunk = stale_ids[i : i + 500]
                    placeholders = ",".join(["?"] * len(chunk))
                    conn.execute(
                        f"DELETE FROM fints_transactions WHERE source = ? AND tx_id IN ({placeholders})",
                        (managed_src, *chunk),
                    )

        if retention_days > 0:
            cutoff = (datetime.now(UTC) - timedelta(days=int(retention_days))).strftime(
                "%Y-%m-%d"
            )
            conn.execute("DELETE FROM fints_transactions WHERE tx_date < ?", (cutoff,))
            conn.execute(
                "DELETE FROM fints_snapshots WHERE snapshot_date < ?", (cutoff,)
            )

        conn.execute("DELETE FROM fints_manual_accounts")
        if manual_accounts:
            conn.executemany(
                "INSERT INTO fints_manual_accounts (account_id, name, balance, account_type, currency, iban, interest_rate, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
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

        conn.execute("DELETE FROM fints_category_rules")
        if category_rules:
            conn.executemany(
                "INSERT INTO fints_category_rules (pattern, category) VALUES (?, ?)",
                [
                    (
                        str(r.get("pattern") or "")[:128],
                        str(r.get("category") or "")[:64],
                    )
                    for r in category_rules
                    if r.get("pattern") and r.get("category")
                ],
            )

        conn.execute("DELETE FROM fints_budgets")
        if budgets:
            conn.executemany(
                "INSERT INTO fints_budgets (category, monthly_limit) VALUES (?, ?)",
                [(str(k)[:64], float(v)) for k, v in budgets.items()],
            )

        meta_payload = json.dumps(
            {
                "asset_overrides": asset_overrides or {},
                "inflation_cache": inflation_cache or {},
            },
            ensure_ascii=False,
        )
        conn.execute(
            "INSERT INTO fints_kv_store (store_key, payload, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) ON CONFLICT(store_key) DO UPDATE SET payload = excluded.payload, updated_at = CURRENT_TIMESTAMP",
            ("history:meta", meta_payload),
        )
        for kv_key, kv_val in (extra_kv or {}).items():
            if kv_val is not None:
                conn.execute(
                    "INSERT INTO fints_kv_store (store_key, payload, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) ON CONFLICT(store_key) DO UPDATE SET payload = excluded.payload, updated_at = CURRENT_TIMESTAMP",
                    (f"hub:{kv_key}"[:191], json.dumps(kv_val, ensure_ascii=False)),
                )
        if exclusions is not None:
            conn.execute("DELETE FROM fints_exclusions")
            if exclusions:
                conn.executemany(
                    "INSERT INTO fints_exclusions (item_type, item_id, reason, status, payload_json) VALUES (?, ?, ?, ?, ?)",
                    [(str(ex.get("item_type") or "tx")[:32], str(ex.get("item_id") or "")[:128], str(ex.get("reason") or "")[:128], str(ex.get("status") or "excluded")[:32], json.dumps(ex.get("payload") or {}, ensure_ascii=False)) for ex in exclusions if ex.get("item_id")],
                )
        conn.commit()
    finally:
        conn.close()


def _load_local_history_sync(db_path: str) -> dict[str, Any]:
    conn = _open_sqlite(db_path)
    try:
        out: dict[str, Any] = {
            "transactions": {},
            "snapshots": {},
            "manual_accounts": {},
            "category_rules": [],
            "budgets": {},
            "asset_overrides": {},
        }
        for row in conn.execute(
            "SELECT tx_id, account_id, tx_date, amount, currency, purpose, applicant_name, category, is_internal, source, payment_method, metadata_json FROM fints_transactions"
        ):
            tx_id = str(row[0])
            tx_item: dict[str, Any] = {
                "id": tx_id, "tx_id": tx_id, "account_id": str(row[1]), "date": str(row[2])[:10],
                "amount": float(row[3]), "currency": str(row[4] or "EUR"), "purpose": str(row[5] or ""),
                "applicant_name": str(row[6] or ""), "category": str(row[7] or "Other"),
                "is_internal": bool(row[8]), "source": str(row[9] or "fints"),
                "payment_method": str(row[10] or "") if len(row) > 10 else "",
            }
            out["transactions"][tx_id] = apply_tx_metadata(tx_item, row[11] if len(row) > 11 else "")
        for row in conn.execute(
            "SELECT snapshot_date, net_worth, total_cash, total_depot, etfs_total, stocks_total, crypto_total, etc_total, snapshot_source, backfilled, interpolated, outlier_reason, incomplete FROM fints_snapshots"
        ):
            dt_str = str(row[0])[:10]
            out["snapshots"][dt_str] = {
                "date": dt_str, "net_worth": float(row[1]), "total_net_worth": float(row[1]),
                "total_cash": float(row[2]), "total_depot": float(row[3]),
                "etfs_total": None if row[4] is None else float(row[4]),
                "stocks_total": None if row[5] is None else float(row[5]),
                "crypto_total": None if row[6] is None else float(row[6]),
                "etc_total": None if row[7] is None else float(row[7]),
                "source": str(row[8] or ""), "backfilled": bool(row[9]), "interpolated": bool(row[10]),
                **({"outlier_reason": str(row[11])} if row[11] else {}),
                **({"incomplete": True} if len(row) > 12 and row[12] else {}),
            }
        for row in conn.execute(
            "SELECT account_id, name, balance, account_type, currency, iban, interest_rate, updated_at FROM fints_manual_accounts"
        ):
            aid = str(row[0])
            out["manual_accounts"][aid] = {
                "id": aid, "name": str(row[1]), "balance": float(row[2]), "type": str(row[3]),
                "currency": str(row[4]), "iban": str(row[5] or ""), "updated_at": str(row[7] or ""),
                **({"interest_rate": float(row[6])} if row[6] is not None else {}),
            }
        out["category_rules"] = [
            {"pattern": str(r[0]), "category": str(r[1])}
            for r in conn.execute("SELECT pattern, category FROM fints_category_rules")
        ]
        out["budgets"] = {
            str(r[0]): float(r[1])
            for r in conn.execute("SELECT category, monthly_limit FROM fints_budgets")
        }
        meta_row = conn.execute(
            "SELECT payload FROM fints_kv_store WHERE store_key = ?", ("history:meta",)
        ).fetchone()
        if meta_row and meta_row[0]:
            meta = json.loads(meta_row[0])
            if isinstance(meta.get("asset_overrides"), dict):
                out["asset_overrides"] = meta["asset_overrides"]
            if isinstance(meta.get("inflation_cache"), dict):
                out["inflation_cache"] = meta["inflation_cache"]
        for k_row in conn.execute("SELECT store_key, payload FROM fints_kv_store WHERE store_key LIKE 'hub:%'"):
            if k_row[1]:
                out[str(k_row[0])[4:]] = json.loads(k_row[1])
        out["exclusions"] = [
            {"item_type": str(r[0]), "item_id": str(r[1]), "reason": str(r[2] or ""), "status": str(r[3] or "excluded"), "payload": json.loads(r[4]) if r[4] else {}}
            for r in conn.execute("SELECT item_type, item_id, reason, status, payload_json FROM fints_exclusions")
        ]
        return out
    finally:
        conn.close()


async def async_sync_local_db(
    hass: HomeAssistant,
    *,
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
    """Sync hub data to local SQLite DB (.storage/finance_hub.db) in executor."""
    db_path = get_local_db_path(hass)
    if not db_path:
        return False
    try:
        await hass.async_add_executor_job(
            lambda: _sync_local_history_sync(
                db_path=db_path, portfolio=portfolio, transactions=transactions,
                own_ibans=own_ibans, own_names=own_names,
                manual_accounts=manual_accounts, category_rules=category_rules,
                budgets=budgets, asset_overrides=asset_overrides,
                inflation_cache=inflation_cache, extra_kv=extra_kv,
                exclusions=exclusions, repaired_snapshots=repaired_snapshots,
                retention_days=retention_days,
                record_today_snapshot=record_today_snapshot,
            )
        )
        return True
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Local SQLite sync failed (%s): %s", db_path, err)
        return False


async def async_load_history_from_local_db(
    hass: HomeAssistant,
) -> dict[str, Any] | None:
    """Hydrate history store from local SQLite DB."""
    db_path = get_local_db_path(hass)
    if not db_path or not os.path.exists(db_path):
        return None
    try:
        return await hass.async_add_executor_job(
            lambda: _load_local_history_sync(db_path)
        )
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Local SQLite history load skipped: %s", err)
        return None
