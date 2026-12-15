"""Tests for cross-source transaction deduplication, PayPal pass-throughs, and delta sync."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.dedup import deduplicate_transactions
from custom_components.finance_hub.providers.moneymanager import MoneyManagerCoordinator


def test_cross_source_fints_psd2_mm_and_paypal_passthrough_dedup() -> None:
    """FinTS > PSD2 > MoneyManager dedup and PayPal pass-through flagging."""
    txs = [
        # Same ING bank via FinTS and PSD2
        {
            "id": "fints_1",
            "account_id": "ing_giro",
            "bank_name": "ING Deutschland",
            "date": "2026-12-10",
            "amount": -45.00,
            "purpose": "REWE SAGT DANKE",
            "source": "fints",
        },
        {
            "id": "psd2_1",
            "account_id": "psd2_ing",
            "bank_name": "ING (PSD2)",
            "date": "2026-12-11",
            "amount": -45.00,
            "purpose": "REWE SAGT DANKE",
            "source": "enable_banking",
        },
        # MoneyManager duplicate of same REWE purchase
        {
            "id": "mm_1",
            "account_id": "mm:Giro",
            "date": "2026-12-10",
            "amount": -45.00,
            "purpose": "Rewe",
            "source": "moneymanager",
        },
        # PayPal purchase + ING PayPal pass-through debit
        {
            "id": "pp_1",
            "account_id": "paypal_1",
            "bank_name": "PayPal (PSD2)",
            "date": "2026-12-08",
            "amount": -29.99,
            "purpose": "Spotify",
            "source": "enable_banking",
        },
        {
            "id": "ing_pp",
            "account_id": "ing_giro",
            "bank_name": "ING Deutschland",
            "date": "2026-12-09",
            "amount": -29.99,
            "applicant_name": "PayPal Europe",
            "purpose": "PP.1234.PP . SPOTIFY",
            "source": "fints",
        },
    ]

    res = deduplicate_transactions(txs)
    ids = {t["id"] for t in res}
    assert "fints_1" in ids
    assert "psd2_1" not in ids
    assert "mm_1" not in ids
    assert "pp_1" in ids
    assert "ing_pp" in ids
    ing_pp = next(t for t in res if t["id"] == "ing_pp")
    assert ing_pp["is_internal"] is True
    assert ing_pp["dedup_reason"] == "paypal_passthrough"


@pytest.mark.asyncio
async def test_moneymanager_coordinator_initial_full_then_3d_delta() -> None:
    """First MM sync runs full_sync=True; subsequent poll runs delta with 3-day overlap."""
    hass = MagicMock()
    hass.config_entries.async_entries.return_value = []
    entry = SimpleNamespace(
        entry_id="mm_1",
        title="MoneyManager",
        data={"host": "127.0.0.1", "port": 8888, "password": ""},
        options={},
    )
    with patch("custom_components.finance_hub.mariadb_kv.Store") as mock_store:
        mock_store.return_value.async_save = AsyncMock()
        mock_store.return_value.async_load = AsyncMock(return_value=None)
        coord = MoneyManagerCoordinator(hass, entry)  # type: ignore[arg-type]
        coord.client.fetch_all_data = AsyncMock(  # type: ignore[method-assign]
            return_value={"transactions": [{"mbDate": "2026-12-10"}]}
        )

        # 1st poll: full_sync=True
        await coord._async_update_data()
        coord.client.fetch_all_data.assert_called_with(full_sync=True, since_date=None)

        # 2nd poll: full_sync=False, since_date=2026-12-07 (3-day overlap)
        coord.client.fetch_all_data.reset_mock()
        await coord._async_update_data()
        coord.client.fetch_all_data.assert_called_with(
            full_sync=False, since_date="2026-12-07"
        )
