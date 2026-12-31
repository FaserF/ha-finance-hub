"""Persistent storage for FinTS transactions, snapshots, manual accounts, and rules."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
MAX_TRANSACTIONS = 10000
MAX_SNAPSHOTS = 1825  # 5 years of daily snapshots


def compute_transaction_id(account_id: str, tx: dict[str, Any]) -> str:
    """Compute a deterministic deduplication ID for a transaction."""
    tx_date = str(tx.get("date") or "").strip()[:10]
    amount = f"{float(tx.get('amount') or 0.0):.2f}"
    currency = str(tx.get("currency") or "EUR").strip().upper()
    purpose = " ".join(str(tx.get("purpose") or "").lower().split())
    applicant = " ".join(str(tx.get("applicant_name") or "").lower().split())
    payload = f"{account_id}|{tx_date}|{amount}|{currency}|{purpose}|{applicant}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _parse_german_float(raw: str) -> float:
    """Parse both German (1.234,56) and standard (1234.56) numeric strings."""
    cleaned = raw.strip().replace("€", "").replace("EUR", "").strip()
    if not cleaned:
        return 0.0
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    return float(cleaned)


def _normalize_date(raw: str) -> str:
    """Normalize DD.MM.YYYY or YYYY-MM-DD date strings to YYYY-MM-DD."""
    val = raw.strip()[:10]
    if len(val) == 10 and val[2] == "." and val[5] == ".":
        day, month, year = val.split(".")
        return f"{year}-{month}-{day}"
    return val


def parse_csv_transactions(
    csv_content: str,
    source_type: str,
    account_id: str,
) -> list[dict[str, Any]]:
    """Parse CSV, JSON, or MT940 backfill content into normalized transaction dicts."""
    if source_type == "mt940":
        import mt940

        statements = mt940.parse(csv_content)
        mt_results: list[dict[str, Any]] = []
        for stmt in statements:
            for item in getattr(stmt, "transactions", None) or []:
                tdata = getattr(item, "data", None) or {}
                amt_obj = tdata.get("amount")
                raw_amt = getattr(amt_obj, "amount", amt_obj)
                if raw_amt is None:
                    continue
                cur = str(getattr(amt_obj, "currency", None) or tdata.get("currency") or "EUR").upper()
                tx_date = _normalize_date(str(tdata.get("date") or tdata.get("entry_date") or ""))
                if not tx_date:
                    continue
                tx = {
                    "account_id": account_id,
                    "date": tx_date,
                    "amount": round(float(raw_amt), 2),
                    "currency": cur,
                    "purpose": str(tdata.get("purpose") or tdata.get("transaction_details") or ""),
                    "applicant_name": str(tdata.get("applicant_name") or ""),
                    "source": "import_mt940",
                }
                tx["id"] = compute_transaction_id(account_id, tx)
                mt_results.append(tx)
        return mt_results

    if source_type == "json":
        data = json.loads(csv_content)
        items = data if isinstance(data, list) else data.get("transactions", [])
        parsed: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            tx = {
                "account_id": str(item.get("account_id") or account_id),
                "date": _normalize_date(str(item.get("date") or "")),
                "amount": float(item.get("amount") or 0.0),
                "currency": str(item.get("currency") or "EUR").upper(),
                "purpose": str(item.get("purpose") or item.get("description") or ""),
                "applicant_name": str(
                    item.get("applicant_name") or item.get("payee") or ""
                ),
                "source": "import_json",
            }
            if tx["date"]:
                tx["id"] = compute_transaction_id(tx["account_id"], tx)
                parsed.append(tx)
        return parsed

    lines = [ln for ln in csv_content.splitlines() if ln.strip()]
    if not lines:
        return []

    delimiter = ";" if lines[0].count(";") >= lines[0].count(",") else ","
    # ING CSV exports often have metadata header rows before the actual column header
    start_idx = 0
    if source_type == "ing_csv":
        for idx, line in enumerate(lines[:20]):
            lower = line.lower()
            if "buchung" in lower and "betrag" in lower:
                start_idx = idx
                break

    reader = csv.DictReader(
        io.StringIO("\n".join(lines[start_idx:])), delimiter=delimiter
    )
    results: list[dict[str, Any]] = []
    for row in reader:
        norm_row = {
            str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k
        }
        if source_type == "revolut_csv":
            raw_date = (
                norm_row.get("completed date") or norm_row.get("started date") or ""
            )
            raw_amt = norm_row.get("amount") or "0"
            purpose = norm_row.get("description") or ""
            applicant = norm_row.get("description") or ""
            currency = norm_row.get("currency") or "EUR"
        elif source_type == "ing_csv":
            raw_date = norm_row.get("buchung") or norm_row.get("valuta") or ""
            raw_amt = norm_row.get("betrag") or "0"
            purpose = norm_row.get("verwendungszweck") or ""
            applicant = (
                norm_row.get("auftraggeber/empfänger")
                or norm_row.get("auftraggeber/empfaenger")
                or ""
            )
            currency = norm_row.get("währung") or norm_row.get("waehrung") or "EUR"
        else:
            raw_date = norm_row.get("date") or norm_row.get("buchung") or ""
            raw_amt = norm_row.get("amount") or norm_row.get("betrag") or "0"
            purpose = norm_row.get("purpose") or norm_row.get("description") or ""
            applicant = norm_row.get("applicant_name") or norm_row.get("payee") or ""
            currency = norm_row.get("currency") or "EUR"

        tx_date = _normalize_date(raw_date)
        if not tx_date:
            continue
        try:
            amount = _parse_german_float(raw_amt)
        except ValueError:
            continue

        tx = {
            "account_id": account_id,
            "date": tx_date,
            "amount": round(amount, 2),
            "currency": currency.upper() or "EUR",
            "purpose": purpose,
            "applicant_name": applicant,
            "source": source_type,
        }
        tx["id"] = compute_transaction_id(account_id, tx)
        results.append(tx)
    return results


_PRESERVE_WHEN_EMPTY = frozenset({
    "applicant_name",
    "purpose",
    "category",
    "display_name",
    "payment_method",
})
_PROTECTED_USER_KEYS = frozenset({
    "mm_category",
    "display_name",
    "mm_note",
    "detail",
    "payment_method",
    "is_internal",
    "reviewed",
    "reviewed_at",
    "category",
    "user_edited",
    "paperless_doc_id",
    "paperless_url",
    "paperless_title",
    "paperless_matched_at",
    "paperless_match_score",
    "paperless_match_method",
    "invoice_ref",
    "doc_kind",
    "gross_amount",
    "net_amount",
    "vat_amount",
    "vendor_iban",
    "gross_salary",
    "net_salary",
    "receipt_id",
    "receipt_provider",
    "receipt_store",
    "receipt_items",
    "receipt_url",
    "receipt_subtotal",
    "receipt_matched_at",
    "discounts_total",
})


class FinTSHistoryStore:
    """Manage persistent transactions, daily snapshots, manual accounts, and rules."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize the persistent store for a config entry."""
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"fints.history_{entry_id}",
        )
        self._loaded = False
        self.unlimited = False
        self.retention_days = 0
        self.data: dict[str, Any] = {
            "transactions": {},
            "snapshots": {},
            "manual_accounts": {},
            "category_rules": [],
            "asset_overrides": {},
            "interest_rate_overrides": {},
            "budgets": {},
            "contracts_meta": {},
            "reimbursements": {},
            "transfer_pairs": [],
            "rejected_transfer_pairs": [],
            "hidden_merchants": [],
            "life_areas": [],
            "tax_overrides": {},
            "hidden_accounts": [],
        }

    async def async_load(self) -> None:
        """Load persisted history from HA .storage, preserving dynamic keys."""
        if self._loaded:
            return
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            for key, val in stored.items():
                if key in self.data:
                    if isinstance(val, type(self.data[key])):
                        self.data[key] = val
                elif val is not None:
                    self.data[key] = val
        self._loaded = True

    async def async_save(self) -> None:
        """Persist current history state to HA .storage."""
        await self._store.async_save(self.data)

    def upsert_transactions(
        self,
        account_id: str,
        transactions: list[dict[str, Any]],
        source: str = "fints",
    ) -> int:
        """Merge transactions with deduplication; returns count of newly added items."""
        tx_map: dict[str, dict[str, Any]] = self.data["transactions"]
        added = 0
        for raw in transactions:
            tx = {
                "account_id": str(raw.get("account_id") or account_id),
                "date": _normalize_date(str(raw.get("date") or "")),
                "amount": round(float(raw.get("amount") or 0.0), 2),
                "currency": str(raw.get("currency") or "EUR").upper(),
                "purpose": str(raw.get("purpose") or ""),
                "applicant_name": str(raw.get("applicant_name") or ""),
                "source": str(raw.get("source") or source),
            }
            if not tx["date"]:
                continue
            tx_id = str(raw.get("id") or compute_transaction_id(tx["account_id"], tx))
            tx["id"] = tx_id
            for extra_k, extra_v in raw.items():
                if extra_k not in tx and extra_v is not None:
                    tx[extra_k] = extra_v
            if not str(tx.get("tx_id") or "").strip():
                tx["tx_id"] = tx_id
            existing = tx_map.get(tx_id)
            if existing is None:
                added += 1
                tx_map[tx_id] = tx
            else:
                merged = dict(existing)
                for k, v in tx.items():
                    if k in _PRESERVE_WHEN_EMPTY and (v is None or v == ""):
                        continue
                    if k in _PROTECTED_USER_KEYS and k in existing and existing[k] not in (None, ""):
                        if k not in raw or raw[k] in (None, ""):
                            continue
                    merged[k] = v
                tx_map[tx_id] = merged

        if self.retention_days > 0:
            cutoff = (
                datetime.now(UTC) - timedelta(days=int(self.retention_days))
            ).strftime("%Y-%m-%d")
            self.data["transactions"] = {
                k: v for k, v in tx_map.items() if str(v.get("date") or "") >= cutoff
            }
        elif not self.unlimited and len(tx_map) > MAX_TRANSACTIONS:
            sorted_items = sorted(
                tx_map.items(),
                key=lambda item: item[1].get("date", ""),
                reverse=True,
            )[:MAX_TRANSACTIONS]
            self.data["transactions"] = dict(sorted_items)
        return added

    def remove_transactions(self, tx_ids: list[str]) -> int:
        """Remove transactions by ID and return count removed."""
        tx_map: dict[str, dict[str, Any]] = self.data["transactions"]
        removed = 0
        for tx_id in tx_ids:
            if tx_id in tx_map:
                del tx_map[tx_id]
                removed += 1
        return removed

    def record_daily_snapshot(self, snapshot: dict[str, Any]) -> None:
        """Record or update today's clean live portfolio & net-worth snapshot."""
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        snapshots: dict[str, dict[str, Any]] = self.data["snapshots"]
        clean = {
            "date": today,
            **snapshot,
            "source": str(snapshot.get("source") or "live"),
            "backfilled": bool(snapshot.get("backfilled", False)),
            "interpolated": bool(snapshot.get("interpolated", False)),
        }
        clean.pop("outlier_reason", None)
        clean.pop("incomplete", None)
        cls_keys = ("etfs_total", "stocks_total", "crypto_total", "etc_total")
        if clean["source"] == "live" and all(
            isinstance(clean.get(k), (int, float)) for k in cls_keys
        ):
            cls_sum = round(sum(float(clean[k]) for k in cls_keys), 2)
            raw_depot = round(float(clean.get("total_depot") or 0.0), 2)
            if abs(raw_depot - cls_sum) > 0.05 and cls_sum > 0:
                clean["total_depot"] = cls_sum
                clean["net_worth"] = round(float(clean.get("total_cash") or 0.0) + cls_sum, 2)
        snapshots[today] = clean
        if self.retention_days > 0:
            cutoff = (
                datetime.now(UTC) - timedelta(days=int(self.retention_days))
            ).strftime("%Y-%m-%d")
            self.data["snapshots"] = {k: v for k, v in snapshots.items() if k >= cutoff}
        elif not self.unlimited and len(snapshots) > MAX_SNAPSHOTS:
            keys = sorted(snapshots.keys(), reverse=True)[:MAX_SNAPSHOTS]
            self.data["snapshots"] = {k: snapshots[k] for k in keys}

    def upsert_manual_account(
        self,
        account_id: str,
        name: str,
        balance: float,
        account_type: str = "girokonto",
        currency: str = "EUR",
        iban: str = "",
        interest_rate: float | str | None = None,
    ) -> None:
        """Create or update a manual/external account (e.g., Revolut, Tagesgeld, Loan)."""
        entry: dict[str, Any] = {
            "id": account_id,
            "name": name,
            "balance": round(float(balance), 2),
            "type": account_type,
            "currency": currency.upper(),
            "iban": iban.replace(" ", "").upper(),
            "updated_at": datetime.now(UTC).isoformat(),
        }
        if interest_rate is not None and str(interest_rate).strip() != "":
            entry["interest_rate"] = interest_rate
        self.data["manual_accounts"][account_id] = entry

    def delete_manual_account(self, account_id: str) -> bool:
        """Delete a manual account by ID. Returns True if removed."""
        return self.data["manual_accounts"].pop(account_id, None) is not None

    def set_category_rule(self, pattern: str, category: str) -> None:
        """Add or update a transaction categorization rule."""
        rules: list[dict[str, str]] = self.data["category_rules"]
        norm_pat = pattern.strip().lower()
        for rule in rules:
            if rule.get("pattern") == norm_pat:
                rule["category"] = category.strip()
                return
        rules.append({"pattern": norm_pat, "category": category.strip()})

    def delete_category_rule(self, pattern: str) -> bool:
        """Delete a categorization rule by normalized pattern. Returns True if removed."""
        norm_pat = pattern.strip().lower()
        rules: list[dict[str, str]] = self.data["category_rules"]
        before = len(rules)
        self.data["category_rules"] = [
            r for r in rules if str(r.get("pattern") or "").strip().lower() != norm_pat
        ]
        return len(self.data["category_rules"]) < before

    def set_budget(self, category: str, monthly_limit: float) -> None:
        """Set a monthly budget limit for a category."""
        self.data["budgets"][category.strip()] = round(float(monthly_limit), 2)

    def delete_budget(self, category: str) -> bool:
        """Delete a monthly budget by category. Returns True if removed."""
        return self.data["budgets"].pop(category.strip(), None) is not None

    def set_asset_override(self, identifier: str, asset_class: str) -> None:
        """Override asset class (etf, stock, crypto, other) for an ISIN/ticker."""
        self.data["asset_overrides"][identifier.strip().upper()] = (
            asset_class.strip().lower()
        )

    def delete_asset_override(self, identifier: str) -> bool:
        """Delete an asset class override by ISIN/ticker. Returns True if removed."""
        return (
            self.data["asset_overrides"].pop(identifier.strip().upper(), None)
            is not None
        )

    def set_account_interest_rate(
        self, account_key: str, interest_rate: float | None
    ) -> None:
        """Set or clear a per-account interest rate override (% p.a.)."""
        overrides = self.data.setdefault("interest_rate_overrides", {})
        clean_key = account_key.strip()
        if not clean_key:
            return
        if interest_rate is None:
            overrides.pop(clean_key, None)
        else:
            overrides[clean_key] = round(float(interest_rate), 4)

    def get_all_transactions(self) -> list[dict[str, Any]]:
        """Return all stored transactions sorted newest first, ensuring non-empty tx_id."""
        out: list[dict[str, Any]] = []
        for tx in self.data["transactions"].values():
            if isinstance(tx, dict) and not str(tx.get("tx_id") or "").strip():
                tx_id = str(tx.get("id") or "").strip()
                if tx_id:
                    tx["tx_id"] = tx_id
            out.append(tx)
        return sorted(out, key=lambda t: t.get("date", ""), reverse=True)

    def get_recent_snapshots(self, days: int = 30) -> list[dict[str, Any]]:
        """Return recent daily snapshots sorted oldest to newest."""
        keys = sorted(self.data["snapshots"].keys())[-days:]
        return [self.data["snapshots"][k] for k in keys]
