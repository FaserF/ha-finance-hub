"""Tests for MacroDataClient (ECB, Bundesbank, Eurostat, Destatis) and macro sensors."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.analytics_sensor import (
    FinTSAnalyticsSensorDescription,
)
from custom_components.finance_hub.macro_client import (
    MacroDataClient,
    build_macro_sensor_descriptions,
    parse_bundesbank_sdmx_value,
    parse_destatis_vpi_yoy,
    parse_ecb_sdmx_value,
    parse_eurostat_value,
)


def test_parse_ecb_bundesbank_eurostat_destatis() -> None:
    """Verify SDMX-JSON, Eurostat JSON-stat, and Destatis GENESIS parsers."""
    ecb_payload = {
        "dataSets": [{"series": {"0:0": {"observations": {"0": [2.5, 0]}}}}],
        "structure": {
            "dimensions": {"observation": [{"values": [{"id": "2026-09-16"}]}]}
        },
    }
    assert parse_ecb_sdmx_value(ecb_payload) == (2.5, "2026-09-16")

    bbk_payload = {
        "data": {
            "dataSets": [{"series": {"0:0": {"observations": {"0": ["0.54", 1]}}}}],
            "structure": {
                "dimensions": {"observation": [{"values": [{"id": "2026-10"}]}]}
            },
        }
    }
    assert parse_bundesbank_sdmx_value(bbk_payload) == (0.54, "2026-10")

    estat_payload = {
        "value": {"0": 2.7},
        "dimension": {"time": {"category": {"index": {"2026-11": 0}}}},
    }
    assert parse_eurostat_value(estat_payload) == (2.7, "2026-11")

    destatis_payload = {
        "Object": {
            "Content": "2026;Oktober;121,1;+2,3;0,2\n2026;November;121,5;+2,4;0,3\n"
        }
    }
    assert parse_destatis_vpi_yoy(destatis_payload) == (2.4, "2026-November")


@pytest.mark.asyncio
async def test_macro_client_cache_and_fallback() -> None:
    """MacroDataClient uses HubStore cache within refresh_days and falls back to Eurostat for DE inflation."""
    hass = MagicMock()
    hass.config_entries.async_entries.return_value = []

    with patch("custom_components.finance_hub.macro_client.HubStore") as mock_hs:
        store_inst = mock_hs.return_value
        store_inst.async_load = AsyncMock(return_value=None)
        store_inst.async_save = AsyncMock()

        client = MacroDataClient(hass)

        async def _fake_fetch(url: str, headers=None):
            if "FM/B.U2.EUR.4F.KR.DFR.LEV" in url:
                return {
                    "dataSets": [{"series": {"0:0": {"observations": {"0": [2.5]}}}}],
                    "structure": {
                        "dimensions": {
                            "observation": [{"values": [{"id": "2026-09-16"}]}]
                        }
                    },
                }
            if "BBIM1/M.DE.B.L21" in url:
                return {
                    "data": {
                        "dataSets": [
                            {"series": {"0:0": {"observations": {"0": ["0.54"]}}}}
                        ],
                        "structure": {
                            "dimensions": {
                                "observation": [{"values": [{"id": "2026-10"}]}]
                            }
                        },
                    }
                }
            if "geo=DE" in url:
                return {
                    "value": {"0": 2.7},
                    "dimension": {"time": {"category": {"index": {"2026-11": 0}}}},
                }
            return None

        client._fetch_json = AsyncMock(side_effect=_fake_fetch)  # type: ignore[method-assign]
        res = await client.async_get_macro_data(refresh_days=7, destatis_token="")
        assert res["values"]["ecb_deposit_rate"] == 2.5
        assert res["values"]["bundesbank_tagesgeld_rate"] == 0.54
        assert res["values"]["de_inflation_rate"] == 2.7
        assert res["sources"]["de_inflation_rate"] == "Eurostat (DE HICP)"

        # Second call within 7d returns cached without re-fetching
        client._fetch_json.reset_mock()
        res2 = await client.async_get_macro_data(refresh_days=7)
        assert res2["values"]["ecb_deposit_rate"] == 2.5
        client._fetch_json.assert_not_called()

        # Sensor descriptions extract macro values cleanly
        descs = build_macro_sensor_descriptions(FinTSAnalyticsSensorDescription)
        assert len(descs) == 5
        d_map = {d.key: d for d in descs}
        hub_data = {
            "macro": res,
            "portfolio": {
                "weighted_cash_interest_rate": 1.5,
                "tagesgeld_spread_vs_bundesbank": 0.96,
            },
        }
        assert d_map["macro_ecb_deposit_rate"].value_fn(hub_data) == 2.5
        assert d_map["macro_bundesbank_tagesgeld_rate"].value_fn(hub_data) == 0.54
        assert d_map["macro_de_inflation_rate"].value_fn(hub_data) == 2.7
        assert datetime.fromisoformat(res["fetched_at"]).tzinfo == UTC
