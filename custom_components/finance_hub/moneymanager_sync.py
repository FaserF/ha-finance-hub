"""Full MoneyManager history import, recurring rules, multi-year stats, and reverse export."""

from __future__ import annotations

import calendar
import csv
import io
import logging
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

import aiohttp

from .analytics import is_internal_transfer
from .dedup import deduplicate_transactions
from .providers.moneymanager import (
    MoneyManagerApiClient,
    extract_moneymanager_transactions,
)

_LOGGER = logging.getLogger(__name__)


async def async_fetch_all_moneymanager_history(
    client: MoneyManagerApiClient,
    cached_data: dict[str, Any] | None = None,
    years_back: int = 6,
) -> list[dict[str, Any]]:
    """Fetch all available historical years from MoneyManager PC Manager, or fallback to cache."""
    raw_rows: list[dict[str, Any]] = []
    try:
        init_data = await client.request("moneyBook/getInitData", timeout=5)
        mbid = str((init_data.get("initData") or {}).get("mbid", "1"))
        cur_year = datetime.now(UTC).year
        session = await client._get_session()
        cookies = {"sessionid": client._session_id} if client._session_id else {}
        for yr in range(cur_year - years_back, cur_year + 1):
            async with session.get(
                f"{client.base_url}/moneyBook/getDataByPeriod",
                params={
                    "startDate": f"{yr}-01-01",
                    "endDate": f"{yr}-12-31",
                    "mbid": mbid,
                    "start": "0",
                    "limit": "2000",
                },
                headers={"User-Agent": "HomeAssistant-FinanceHub/1.0"},
                cookies=cookies,
                timeout=aiohttp.ClientTimeout(total=8),
            ) as resp:
                if resp.status != 200:
                    continue
                xml_text = await resp.text(encoding="utf-8", errors="replace")
                root = ET.fromstring(xml_text)
                for row in root.findall("row"):
                    raw_rows.append({child.tag: child.text for child in row})
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Full MoneyManager history fetch fell back to cache: %s", err)

    if raw_rows:
        return extract_moneymanager_transactions({"transactions": raw_rows})
    if cached_data:
        return extract_moneymanager_transactions(cached_data)
    return []


def import_moneymanager_to_history_store(
    history_store: Any,
    mm_txs: list[dict[str, Any]],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Merge MoneyManager transactions into history_store without duplicating FinTS/PSD2."""
    existing = history_store.get_all_transactions()
    existing_ids = {str(t.get("id") or "") for t in existing}
    merged = deduplicate_transactions(existing + mm_txs)
    new_mm = [
        t
        for t in merged
        if str(t.get("source") or "").lower() == "moneymanager"
        and str(t.get("id") or "") not in existing_ids
    ]
    years = sorted({str(t.get("date") or "")[:4] for t in new_mm if t.get("date")})
    if not dry_run and new_mm:
        for t in new_mm:
            history_store.upsert_transactions(
                str(t.get("account_id") or "mm:cash"), [t], source="moneymanager"
            )
    return {
        "dry_run": dry_run,
        "total_fetched": len(mm_txs),
        "imported": len(new_mm),
        "skipped_duplicates": max(0, len(mm_txs) - len(new_mm)),
        "years": years,
        "sample": new_mm[:10],
    }


def _advance_date(d: date, cadence: str) -> date:
    if cadence == "daily":
        return d + timedelta(days=1)
    if cadence == "weekly":
        return d + timedelta(days=7)
    if cadence == "quarterly":
        m = d.month + 3
        y = d.year + (m - 1) // 12
        m = (m - 1) % 12 + 1
        return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))
    if cadence == "yearly":
        y = d.year + 1
        return date(y, d.month, min(d.day, calendar.monthrange(y, d.month)[1]))
    # monthly default
    m = d.month + 1
    y = d.year + (m - 1) // 12
    m = (m - 1) % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def materialize_recurring_transactions(
    history_store: Any,
    *,
    today: date | None = None,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Generate due manual transactions from recurring_rules up to today."""
    rules: list[dict[str, Any]] = list(history_store.data.get("recurring_rules") or [])
    if not rules:
        return []
    ref_today = today or datetime.now(UTC).date()
    existing_ids = {
        str(t.get("id") or "") for t in history_store.get_all_transactions()
    }
    generated: list[dict[str, Any]] = []

    for rule in rules:
        if not rule.get("active", True):
            continue
        rid = str(rule.get("id") or "")
        start_str = str(rule.get("start_date") or "")[:10]
        cadence = str(rule.get("cadence") or "monthly").lower()
        try:
            cur = date.fromisoformat(start_str)
        except ValueError:
            continue
        amt = float(rule.get("amount") or 0.0)
        if str(rule.get("tx_type") or "expense").lower() == "expense":
            amt = -abs(amt)
        elif str(rule.get("tx_type") or "").lower() == "income":
            amt = abs(amt)

        steps = 0
        while cur <= ref_today and steps < 120:
            tx_id = f"rec_{rid}_{cur.isoformat()}"
            if tx_id not in existing_ids:
                tx = {
                    "id": tx_id,
                    "date": cur.isoformat(),
                    "amount": round(amt, 2),
                    "applicant_name": str(rule.get("name") or "Recurring"),
                    "purpose": str(
                        rule.get("note") or rule.get("category") or "Recurring"
                    ),
                    "account_id": str(rule.get("account") or "manual:cash"),
                    "source": "manual_recurring",
                    "mm_category": str(rule.get("category") or ""),
                    "is_internal": str(rule.get("tx_type") or "").lower() == "transfer",
                }
                generated.append(tx)
                existing_ids.add(tx_id)
            cur = _advance_date(cur, cadence)
            steps += 1

    if not dry_run and generated:
        for tx in generated:
            history_store.upsert_transactions(
                str(tx["account_id"]), [tx], source="manual_recurring"
            )
    return generated


def compute_multi_year_summary(
    transactions: list[dict[str, Any]],
    own_ibans: set[str],
    own_names: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate income, expenses, balance, and savings rate by year across all history."""
    by_year: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"income": 0.0, "expenses": 0.0, "tx_count": 0}
    )
    for tx in transactions:
        yr = str(tx.get("date") or "")[:4]
        if len(yr) != 4 or not yr.isdigit():
            continue
        if tx.get("is_internal") or is_internal_transfer(tx, own_ibans, own_names):
            continue
        amt = float(tx.get("amount") or 0.0)
        by_year[yr]["tx_count"] += 1
        if amt >= 0:
            by_year[yr]["income"] += amt
        else:
            by_year[yr]["expenses"] += abs(amt)

    out: list[dict[str, Any]] = []
    for yr in sorted(by_year.keys(), reverse=True):
        inc = round(by_year[yr]["income"], 2)
        exp = round(by_year[yr]["expenses"], 2)
        bal = round(inc - exp, 2)
        rate = round((bal / inc * 100.0), 1) if inc > 0 else 0.0
        out.append(
            {
                "year": yr,
                "income": inc,
                "expenses": exp,
                "balance": bal,
                "savings_rate": rate,
                "tx_count": by_year[yr]["tx_count"],
            }
        )
    return out


def export_moneymanager_tsv(transactions: list[dict[str, Any]]) -> str:
    """Export transactions into MoneyManager Android-compatible TSV format."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n")
    writer.writerow(
        [
            "Date",
            "Account",
            "Category",
            "Subcategory",
            "Note",
            "EUR",
            "Income/Expense",
            "Description",
        ]
    )
    for tx in transactions:
        amt = float(tx.get("amount") or 0.0)
        if tx.get("is_internal"):
            kind = "Transfer-Out" if amt < 0 else "Transfer-In"
        else:
            kind = "Income" if amt >= 0 else "Expense"
        writer.writerow(
            [
                str(tx.get("date") or "")[:10],
                str(tx.get("account_id") or "Cash"),
                str(tx.get("category") or tx.get("mm_category") or "Other"),
                "",
                str(tx.get("applicant_name") or ""),
                f"{abs(amt):.2f}",
                kind,
                str(tx.get("purpose") or ""),
            ]
        )
    return buf.getvalue()


def apply_manual_tx_mutation(
    history_store: Any,
    msg: dict[str, Any],
) -> tuple[str, bool]:
    """Create/update a manual booking or update metadata only on an existing bank tx."""
    import secrets

    tx_map = history_store.data.setdefault("transactions", {})
    req_id = str(msg.get("tx_id") or "").strip()
    existing = tx_map.get(req_id) if (req_id and isinstance(tx_map, dict)) else None
    category = str(msg.get("category") or "Other").strip() or "Other"
    note = str(msg.get("note") or "").strip()
    detail = str(msg.get("detail") or "").strip()
    account = str(msg.get("account") or "Bargeld").strip() or "Bargeld"
    payment_method = str(msg.get("payment_method") or account).strip() or account
    purpose = str(
        msg.get("purpose") or (f"{note} ({detail})".strip(" ()") if detail else note)
    )

    # Never overwrite core bank/PSD2 transaction fields when editing metadata in Haushaltsbuch
    if isinstance(existing, dict) and str(existing.get("source") or "") != "manual":
        updated = dict(existing)
        updated["mm_category"] = category
        updated["category"] = category
        if note:
            updated["display_name"] = note
            updated["mm_note"] = purpose or note
        if detail:
            updated["detail"] = detail
        if msg.get("payment_method"):
            updated["payment_method"] = payment_method
        if msg.get("tx_type") == "transfer":
            updated["is_internal"] = True
        tx_map[req_id] = updated
        return req_id, True

    date_str = str(msg["date"])[:10]
    raw_amt = abs(float(msg["amount"]))
    signed_amt = raw_amt if msg["tx_type"] == "income" else -raw_amt
    tx_id = req_id or (
        f"man_{date_str}_{int(round(raw_amt * 100))}_{secrets.token_hex(4)}"
    )
    tx = {
        "id": tx_id,
        "date": date_str,
        "amount": round(signed_amt, 2),
        "applicant_name": note or category,
        "purpose": purpose,
        "account_id": f"manual:{account}",
        "payment_method": payment_method,
        "note": note,
        "detail": detail,
        "source": "manual",
        "category": category,
        "mm_category": category,
        "is_internal": msg["tx_type"] == "transfer",
    }
    history_store.upsert_transactions(tx["account_id"], [tx], source="manual")
    return tx_id, False


def delete_manual_tx(history_store: Any, tx_id: str) -> bool:
    """Delete a transaction only if it is a manual entry; return True if removed."""
    txs = history_store.data.get("transactions")
    if not isinstance(txs, dict):
        return False
    existing = txs.get(str(tx_id))
    if not isinstance(existing, dict) or str(existing.get("source") or "") not in (
        "manual",
        "manual_recurring",
    ):
        return False
    txs.pop(str(tx_id), None)
    return True
