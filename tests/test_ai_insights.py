"""Unit tests for native HA AI engine, forecasts, YoY reviews, anomalies, and matching."""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.finance_hub.ai_engine import extract_json_object
from custom_components.finance_hub.ai_insights import (
    async_ai_match_document,
    async_generate_ai_insights,
    compute_forecast_baseline,
    compute_yearly_metrics,
    detect_anomaly_candidates,
)


def test_extract_json_object_handles_fences_and_noise() -> None:
    assert extract_json_object('```json\n{"summary": "ok"}\n```') == {"summary": "ok"}
    assert extract_json_object('Antwort: {"match_idx": 1, "confidence": 0.9}') == {
        "match_idx": 1,
        "confidence": 0.9,
    }
    assert extract_json_object("invalid") == {}


def test_yearly_metrics_forecast_and_anomalies() -> None:
    today = date.today()
    txs = [
        {
            "id": "1",
            "date": "2024-06-01",
            "amount": 3000.0,
            "category": "Salary",
            "applicant_name": "ACME",
        },
        {
            "id": "2",
            "date": "2024-06-15",
            "amount": -1000.0,
            "category": "Rent",
            "applicant_name": "Landlord",
        },
        {
            "id": "3",
            "date": (today - timedelta(days=30)).isoformat(),
            "amount": 3200.0,
            "category": "Salary",
            "applicant_name": "ACME",
        },
        {
            "id": "4",
            "date": (today - timedelta(days=25)).isoformat(),
            "amount": -50.0,
            "category": "Food",
            "applicant_name": "Rewe",
        },
        {
            "id": "5",
            "date": (today - timedelta(days=50)).isoformat(),
            "amount": -55.0,
            "category": "Food",
            "applicant_name": "Rewe",
        },
        {
            "id": "6",
            "date": (today - timedelta(days=80)).isoformat(),
            "amount": -48.0,
            "category": "Food",
            "applicant_name": "Rewe",
        },
        {
            "id": "7",
            "date": (today - timedelta(days=10)).isoformat(),
            "amount": -220.0,
            "category": "Food",
            "applicant_name": "Rewe",
        },
    ]
    snaps = {
        "2024-01-01": {"net_worth": 100000.0, "total_depot": 90000.0},
        "2024-12-31": {"net_worth": 120000.0, "total_depot": 108000.0},
    }
    yearly = compute_yearly_metrics(txs, snaps)
    assert yearly["2024"]["income"] == 3000.0
    assert yearly["2024"]["expenses"] == 1000.0
    assert yearly["2024"]["depot_delta"] == 18000.0

    fc = compute_forecast_baseline(txs, snaps)
    assert fc["depot_current"] == 108000.0
    assert fc["projected_12m_savings"] > 0

    anoms = detect_anomaly_candidates(txs)
    assert len(anoms) == 1
    assert anoms[0]["id"] == "7"


@pytest.mark.asyncio
async def test_ai_match_and_generate_insights() -> None:
    hass = MagicMock()
    hass.services.async_call = AsyncMock(
        return_value={
            "response": {
                "speech": {
                    "plain": {
                        "speech": '{"match_idx": 0, "confidence": 0.92, "summary": "Top"}'
                    }
                }
            }
        }
    )
    hit = await async_ai_match_document(
        hass,
        "conversation.omniroute_gateway_assist",
        {"merchant": "Oracle", "amount": -0.88, "date": "2026-11-30"},
        [{"date": "2026-12-03", "amount": -0.88, "applicant_name": "VISA ORACLE"}],
    )
    assert hit is not None
    assert hit["applicant_name"] == "VISA ORACLE"

    hub = MagicMock()
    hub.history_store.get_all_transactions.return_value = [
        {
            "id": "1",
            "date": "2026-01-10",
            "amount": 2500.0,
            "category": "Salary",
            "applicant_name": "ACME",
        }
    ]
    hub.history_store.data = {
        "snapshots": {"2026-01-10": {"net_worth": 50000, "total_depot": 45000}}
    }
    hub.history_store.async_save = AsyncMock()
    insights = await async_generate_ai_insights(
        hass, hub, "conversation.omniroute_gateway_assist", kind="all"
    )
    assert insights["forecast"]["summary"] == "Top"
    assert insights["yoy"]["summary"] == "Top"
    hub.history_store.async_save.assert_awaited_once()
