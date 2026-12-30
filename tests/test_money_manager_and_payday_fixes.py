"""Regression tests for payday forecast, MM dedup, DB delete sync, Haushaltsbuch, snapshot, and TR headers."""

from __future__ import annotations

import base64
import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from custom_components.finance_hub.analytics_rules import categorize_transaction
from custom_components.finance_hub.dedup_mm import find_mm_primary_match
from custom_components.finance_hub.local_db import _sync_local_history_sync
from custom_components.finance_hub.moneymanager_sync import (
    apply_manual_tx_mutation,
    delete_manual_tx,
)
from custom_components.finance_hub.payday import compute_payday_cycle_forecast
from custom_components.finance_hub.traderepublic_auth import _build_tr_web_headers
from custom_components.finance_hub.ws_snapshot import build_copilot_snapshot


def _date_diff(a: str, b: str) -> int:
    return (date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days


def test_payday_ignores_securities_and_paperless_pending() -> None:
    """WP.ABRECHNUNG trades and paperless_pending must not inflate daily_pace_90d."""
    today = date(2026, 12, 20)
    txs = [
        {
            "id": "sal1",
            "date": "2026-10-29",
            "amount": 3500.0,
            "applicant_name": "Example Corp",
            "purpose": "Entgeltzahlung",
            "category": "Salary",
            "is_internal": False,
        },
        {
            "id": "sal2",
            "date": "2026-11-27",
            "amount": 3500.0,
            "applicant_name": "Example Corp",
            "purpose": "Entgeltzahlung",
            "category": "Salary",
            "is_internal": False,
        },
        {
            "id": "etf1",
            "date": "2026-12-14",
            "amount": -10000.0,
            "applicant_name": "Wertpapierabrechnung",
            "purpose": "WP.ABRECHNUNG Kauf ISINIE00B4L5Y983",
            "category": "Other",
            "is_internal": False,
        },
        {
            "id": "pl1",
            "date": "2026-12-10",
            "amount": -500.0,
            "applicant_name": "Example Vendor",
            "purpose": "Pending Invoice",
            "source": "paperless_pending",
            "is_internal": False,
        },
        {
            "id": "groc1",
            "date": "2026-12-15",
            "amount": -90.0,
            "applicant_name": "Supermarket",
            "purpose": "Groceries",
            "category": "Groceries",
            "is_internal": False,
        },
    ]
    res = compute_payday_cycle_forecast(txs, [], today=today)
    assert res["daily_pace_90d"] == 1.0
    assert res["other_spending"] == 90.0


def test_dedup_mm_salary_prefers_entgelt_over_etf_sale() -> None:
    """Fuzzy salary match must pick Entgeltzahlung and never WP.ABRECHNUNG ETF sale."""
    mm_tx = {
        "date": "2026-11-28",
        "amount": 3750.0,
        "applicant_name": "Gehalt",
        "purpose": "Gehalt",
        "account_id": "mm:Giro",
    }
    etf_sale = {
        "id": "etf_sale",
        "date": "2026-11-25",
        "amount": 3790.0,
        "applicant_name": "",
        "purpose": "WP.ABRECHNUNG Verkauf ISINIE0000000001",
    }
    salary = {
        "id": "real_sal",
        "date": "2026-11-27",
        "amount": 3765.0,
        "applicant_name": "Example GmbH",
        "purpose": "Entgeltzahlung",
    }
    d_etf = date(2026, 11, 25).toordinal()
    d_sal = date(2026, 11, 27).toordinal()
    by_ord = {
        d_etf: [(False, 3790.0, "wp.abrechnung verkauf isinie0000000001", etf_sale)],
        d_sal: [(False, 3765.0, "example gmbh entgeltzahlung", salary)],
    }
    matched = find_mm_primary_match(
        mm_tx, date(2026, 11, 28).toordinal(), {"gehalt"}, False, by_ord, _date_diff
    )
    assert matched is salary


def test_local_db_prunes_stale_manual_and_paperless_pending(tmp_path: Path) -> None:
    """DB sync deletes missing manual/paperless_pending rows while keeping fints rows."""
    db_file = str(tmp_path / "finance_hub.db")
    base_portfolio = {
        "total_net_worth": 1000.0,
        "total_cash": 1000.0,
        "total_depot": 0.0,
        "etfs_total": 0.0,
        "stocks_total": 0.0,
        "crypto_total": 0.0,
        "etc_total": 0.0,
        "all_positions": [],
    }
    initial = [
        {"id": "f1", "account_id": "DE00TEST", "date": "2026-12-01", "amount": -10.0, "source": "fints"},
        {"id": "m1", "account_id": "manual:Cash", "date": "2026-12-02", "amount": -5.0, "source": "manual"},
        {"id": "p1", "account_id": "paperless:pending", "date": "2026-12-03", "amount": -20.0, "source": "paperless_pending"},
        {"id": "p2", "account_id": "paperless:pending", "date": "2026-12-04", "amount": -30.0, "source": "paperless_pending"},
    ]
    _sync_local_history_sync(
        db_path=db_file, portfolio=base_portfolio, transactions=initial,
        own_ibans=set(), manual_accounts={}, category_rules=[], budgets={},
    )
    updated = [
        {"id": "p2", "account_id": "paperless:pending", "date": "2026-12-04", "amount": -30.0, "source": "paperless_pending"},
    ]
    _sync_local_history_sync(
        db_path=db_file, portfolio=base_portfolio, transactions=updated,
        own_ibans=set(), manual_accounts={}, category_rules=[], budgets={},
    )
    conn = sqlite3.connect(db_file)
    ids = {r[0] for r in conn.execute("SELECT tx_id FROM fints_transactions").fetchall()}
    conn.close()
    assert ids == {"f1", "p2"}


def test_manual_tx_guards_bank_entries_and_preserves_category() -> None:
    """Manual booking generates unique IDs, keeps explicit category, and protects bank txs."""
    store = MagicMock()
    store.data = {
        "transactions": {
            "bank_1": {
                "id": "bank_1",
                "account_id": "DE00TEST",
                "date": "2026-12-10",
                "amount": -42.0,
                "applicant_name": "Supermarket",
                "purpose": "VISA",
                "source": "fints",
            }
        }
    }

    def _upsert(
        acc_id: str, items: list[dict[str, Any]], source: str = "manual"
    ) -> None:
        for item in items:
            store.data["transactions"][item["id"]] = {**item, "source": source}

    store.upsert_transactions.side_effect = _upsert

    id1, meta1 = apply_manual_tx_mutation(
        store, {"tx_type": "expense", "amount": 15.0, "date": "2026-12-30", "category": "Shopping", "note": "Aldi"}
    )
    id2, meta2 = apply_manual_tx_mutation(
        store, {"tx_type": "expense", "amount": 15.0, "date": "2026-12-30", "category": "Shopping", "note": "Aldi"}
    )
    assert meta1 is False and meta2 is False and id1 != id2
    assert categorize_transaction(store.data["transactions"][id1]) == "Shopping"

    ret_id, meta_bank = apply_manual_tx_mutation(
        store,
        {"tx_id": "bank_1", "tx_type": "income", "amount": 999.0, "date": "2026-01-01", "category": "Dining", "note": "Lunch"},
    )
    assert ret_id == "bank_1" and meta_bank is True
    bank = store.data["transactions"]["bank_1"]
    assert bank["source"] == "fints" and bank["amount"] == -42.0 and bank["date"] == "2026-12-10"
    assert bank["mm_category"] == "Dining"
    assert delete_manual_tx(store, "bank_1") is False
    assert delete_manual_tx(store, id1) is True


def test_ws_snapshot_sorts_txs_and_excludes_pending_from_cashflow() -> None:
    """Snapshot sorts txs newest-first, marks paired transfers internal, and skips paperless_pending."""
    hass = MagicMock()
    hass.data = {}
    hass.config_entries.async_entries.return_value = []
    hub = MagicMock()
    hub._get_hub_options.return_value = {}
    hub.history_store.get_recent_snapshots.return_value = []
    hub.history_store.data = {
        "category_rules": [],
        "budgets": {},
        "manual_accounts": {},
        "exclusions": [],
        "hidden_accounts": [],
        "reimbursements": {},
    }
    hub.data = {
        "portfolio": {},
        "analytics": {},
        "own_ibans": [],
        "own_names": [],
        "paired_transfer_ids": ["t_a", "t_b"],
        "transactions": [
            {"id": "old", "date": "2026-12-01", "amount": -100.0, "account_id": "A", "source": "fints"},
            {"id": "t_a", "date": "2026-12-28", "amount": -500.0, "account_id": "A", "source": "fints"},
            {"id": "t_b", "date": "2026-12-28", "amount": 500.0, "account_id": "B", "source": "fints"},
            {"id": "p1", "date": "2026-12-29", "amount": -999.0, "account_id": "paperless:pending", "source": "paperless_pending"},
            {"id": "new", "date": "2026-12-30", "amount": 200.0, "account_id": "A", "source": "fints"},
        ],
    }
    snap = build_copilot_snapshot(hass, hub)
    assert snap["transactions"][0]["id"] == "new"
    by_id = {t["id"]: t for t in snap["transactions"]}
    assert by_id["t_a"]["is_internal"] is True
    assert snap["analytics"]["cashflow_by_range"]["30D"]["income"] == 200.0
    assert snap["analytics"]["cashflow_by_range"]["30D"]["expenses"] == 100.0


def test_tr_web_headers_identify_home_assistant_chrome() -> None:
    """Direct TR fallback headers send Chrome Client Hints and keep WAF-safe Linux model."""
    headers = _build_tr_web_headers("a" * 64)
    assert "Google Chrome" in headers["Sec-CH-UA"]
    assert headers["Sec-CH-UA-Platform"] == '"Linux"'
    assert headers["Sec-CH-UA-Mobile"] == "?0"
    info = json.loads(base64.b64decode(headers["X-TR-Device-Info"]).decode("utf-8"))
    assert info["model"] == "Linux x86_64"
    assert info["browser"] == "Chrome"
    assert info["os"] == "Linux"


def test_ws_schemas_never_define_reserved_id_key() -> None:
    """No WS command schema may define 'id' (reserved by Home Assistant RPC)."""
    from custom_components.finance_hub.ws_contracts_hygiene import (
        async_register_contracts_hygiene_ws,
    )
    from custom_components.finance_hub.ws_moneymanager import (
        async_register_moneymanager_ws,
    )

    schemas: dict[str, dict[Any, Any]] = {}

    class _FakeWS:
        @staticmethod
        def websocket_command(schema: dict[Any, Any]) -> Any:
            def _dec(fn: Any) -> Any:
                fn._schema = schema
                return fn

            return _dec

        @staticmethod
        def require_admin(fn: Any) -> Any:
            return fn

        @staticmethod
        def async_response(fn: Any) -> Any:
            return fn

        @staticmethod
        def async_register_command(hass: Any, fn: Any) -> None:
            sc = getattr(fn, "_schema", {})
            schemas[str(sc.get("type"))] = sc

    fake_hass = MagicMock()
    async_register_moneymanager_ws(fake_hass, _FakeWS())
    async_register_contracts_hygiene_ws(fake_hass, _FakeWS())
    assert len(schemas) >= 10
    for cmd_type, sc in schemas.items():
        keys = {
            k.schema if hasattr(k, "schema") else k
            for k in sc
        }
        assert "id" not in keys, f"{cmd_type} defines reserved WS key 'id'"


def test_fints_empty_initial_sync_does_not_seal_delta() -> None:
    """Empty initial FinTS fetch must keep initial_full_sync_done False so backfill retries."""
    import asyncio
    from unittest.mock import AsyncMock

    from custom_components.finance_hub.coordinator import FinTSDataUpdateCoordinator

    async def _run() -> None:
        coord = object.__new__(FinTSDataUpdateCoordinator)
        coord.hass = MagicMock()
        coord.entry = MagicMock(entry_id="fints_e2", title="ING", options={}, data={})
        coord.connection_type = "fints"
        coord._delta_meta = {}
        coord._delta_store = MagicMock()
        coord._delta_store.async_save = AsyncMock()
        coord._psd2_store = None
        coord._force_full_sync = False
        coord._configured_tx_days = 90
        coord._clear_auth_repair_issue = MagicMock()  # type: ignore[method-assign]
        coord.client = MagicMock()
        coord.client.fetch_transactions = True
        coord.client.async_fetch_all_data = AsyncMock(
            return_value={
                "accounts": {
                    "DE00000000000000000001": {"balance": 100.0, "transactions": []}
                },
                "tan_required": False,
            }
        )

        await coord._async_update_data()
        assert coord._delta_meta["initial_full_sync_done"] is False
        assert coord._delta_meta["last_tx_date"] == ""

    asyncio.run(_run())
