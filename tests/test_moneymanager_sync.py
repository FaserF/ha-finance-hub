"""Tests for MoneyManager full import, dry-run modes, recurring rules, multi-year stats, and TSV export."""

from __future__ import annotations

from datetime import date
from typing import Any

from custom_components.finance_hub.moneymanager_sync import (
    compute_multi_year_summary,
    export_moneymanager_tsv,
    import_moneymanager_to_history_store,
    materialize_recurring_transactions,
)


class _DummyHistoryStore:
    def __init__(self, initial_txs: list[dict[str, Any]] | None = None) -> None:
        self.data: dict[str, Any] = {
            "transactions": {t["id"]: t for t in (initial_txs or [])},
            "recurring_rules": [],
        }

    def get_all_transactions(self) -> list[dict[str, Any]]:
        return list(self.data["transactions"].values())

    def upsert_transactions(
        self, account_id: str, txs: list[dict[str, Any]], source: str = "fints"
    ) -> int:
        added = 0
        for t in txs:
            tid = str(t.get("id") or "")
            if tid and tid not in self.data["transactions"]:
                self.data["transactions"][tid] = {
                    **t,
                    "source": source,
                    "account_id": account_id,
                }
                added += 1
        return added


def test_import_moneymanager_dry_run_and_apply() -> None:
    """Dry-run previews import without mutating store; real import deduplicates against FinTS."""
    store = _DummyHistoryStore(
        [
            {
                "id": "fints_1",
                "date": "2026-12-02",
                "amount": -81.59,
                "applicant_name": "ALDI",
                "source": "fints",
            }
        ]
    )
    mm_txs = [
        {
            "id": "mm_dup",
            "date": "2026-12-02",
            "amount": -81.59,
            "applicant_name": "Aldi",
            "source": "moneymanager",
        },
        {
            "id": "mm_old_1",
            "date": "2024-05-10",
            "amount": -25.0,
            "applicant_name": "Cinema",
            "source": "moneymanager",
        },
    ]

    dry = import_moneymanager_to_history_store(store, mm_txs, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["imported"] == 1
    assert dry["skipped_duplicates"] == 1
    assert dry["years"] == ["2024"]
    assert len(store.get_all_transactions()) == 1  # untouched

    real = import_moneymanager_to_history_store(store, mm_txs, dry_run=False)
    assert real["dry_run"] is False
    assert real["imported"] == 1
    assert len(store.get_all_transactions()) == 2


def test_recurring_materialization_dry_run_and_idempotency() -> None:
    """Recurring rules generate due occurrences without duplicating on re-run."""
    store = _DummyHistoryStore()
    store.data["recurring_rules"] = [
        {
            "id": "rent",
            "name": "Miete",
            "tx_type": "expense",
            "amount": 1000.0,
            "cadence": "monthly",
            "start_date": "2026-10-01",
            "category": "Housing",
            "account": "Giro",
            "active": True,
        }
    ]
    dry = materialize_recurring_transactions(
        store, today=date(2026, 12, 14), dry_run=True
    )
    assert len(dry) == 3
    assert len(store.get_all_transactions()) == 0

    real = materialize_recurring_transactions(
        store, today=date(2026, 12, 14), dry_run=False
    )
    assert len(real) == 3
    assert len(store.get_all_transactions()) == 3
    # Second run is idempotent
    assert (
        materialize_recurring_transactions(
            store, today=date(2026, 12, 14), dry_run=False
        )
        == []
    )


def test_multi_year_summary_and_tsv_export() -> None:
    """compute_multi_year_summary aggregates years and export_moneymanager_tsv formats TSV."""
    txs = [
        {
            "id": "1",
            "date": "2024-06-01",
            "amount": 3000.0,
            "applicant_name": "Salary",
            "purpose": "Lohn",
        },
        {
            "id": "2",
            "date": "2024-06-02",
            "amount": -1000.0,
            "applicant_name": "Miete",
            "purpose": "Rent",
        },
        {
            "id": "3",
            "date": "2025-01-05",
            "amount": -50.0,
            "applicant_name": "Rewe",
            "purpose": "Food",
        },
    ]
    years = compute_multi_year_summary(txs, own_ibans=set())
    assert [y["year"] for y in years] == ["2025", "2024"]
    assert years[1]["balance"] == 2000.0

    tsv = export_moneymanager_tsv(txs)
    assert "Date\tAccount\tCategory" in tsv
    assert "2024-06-01" in tsv
    assert "Income" in tsv
    assert "Expense" in tsv
