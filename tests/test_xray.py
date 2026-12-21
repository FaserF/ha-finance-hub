"""Unit tests for Security X-Ray & Portfolio Risk/Performance Engine."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.finance_hub.xray import (
    FinTSXRayEngine,
    _parse_justetf_table,
    _TableExtractor,
)


def test_justetf_table_extractor() -> None:
    """Verify stdlib HTML table parser extracts country/sector weights cleanly."""
    html = """
    <html><body>
      <h3>Countries</h3>
      <table>
        <tr><td>United States</td><td>68,42%</td></tr>
        <tr><td>Japan</td><td>5,10%</td></tr>
      </table>
      <h3>Sectors</h3>
      <table>
        <tr><td>Technology</td><td>24.5%</td></tr>
      </table>
    </body></html>
    """
    parser = _TableExtractor()
    parser.feed(html)
    countries = _parse_justetf_table(parser, "Countries")
    sectors = _parse_justetf_table(parser, "Sectors")
    assert countries["United States"] == 68.42
    assert countries["Japan"] == 5.10
    assert sectors["Technology"] == 24.5


def test_compute_performance_risk_metrics() -> None:
    """Verify TTWROR, IZF, volatility, Sharpe, and max drawdown calculation."""
    hass = MagicMock()
    engine = FinTSXRayEngine(hass)
    positions = [
        {"id": "IE00B4L5Y983", "name": "MSCI World", "value": 12000.0, "pnl": 2000.0}
    ]
    snapshots = [
        {"date": "2026-01-01", "total_depot": 10000.0},
        {"date": "2026-01-02", "total_depot": 10500.0},
        {"date": "2026-01-03", "total_depot": 9800.0},
        {"date": "2026-01-04", "total_depot": 12000.0},
    ]
    perf = engine._compute_performance_risk(positions, snapshots, ecb_deposit_rate=2.5)
    assert perf["ttwror_pct"] == 20.0
    assert perf["izf_pct"] == 20.0
    assert perf["max_drawdown_pct"] > 0
    assert perf["volatility_pct"] > 0
    assert "timeframes" in perf
    assert perf["timeframes"]["max"] == 20.0


@pytest.mark.asyncio
async def test_xray_computes_for_panel_even_when_sensor_disabled() -> None:
    """async_compute returns enabled X-Ray payload when force_for_panel=True even if HA sensor is disabled."""
    from unittest.mock import AsyncMock, patch

    hass = MagicMock()
    engine = FinTSXRayEngine(hass)
    engine.is_xray_enabled = MagicMock(return_value=False)  # type: ignore[method-assign]
    engine._ensure_loaded = AsyncMock()  # type: ignore[method-assign]
    engine._store = MagicMock(async_save=AsyncMock())
    with patch.object(engine, "_fetch_justetf", AsyncMock(return_value=None)):
        res = await engine.async_compute(
            positions=[
                {
                    "isin": "IE00B4L5Y983",
                    "name": "MSCI World ETF",
                    "asset_class": "etf",
                    "market_value": 10000.0,
                }
            ],
            snapshots=[],
            force_for_panel=True,
        )
    assert res["enabled"] is True
    assert len(res["regions"]) >= 1


@pytest.mark.asyncio
async def test_fetch_justetf_daily_history_parses_series() -> None:
    """async_fetch_justetf_daily_history parses JustETF performance-chart JSON and validates ISIN."""
    from unittest.mock import AsyncMock

    from custom_components.finance_hub.providers.yahoo import (
        async_fetch_justetf_daily_history,
    )

    resp_mock = MagicMock()
    resp_mock.status = 200
    resp_mock.json = AsyncMock(
        return_value={
            "series": [
                {"date": "2026-12-19", "value": {"raw": 110.25, "localized": "110.25"}},
                {"date": "2026-12-20", "value": {"raw": 111.50, "localized": "111.50"}},
                {"date": "2026-12-21", "value": {"raw": 0, "localized": "0"}},
            ]
        }
    )
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=resp_mock)
    cm.__aexit__ = AsyncMock(return_value=None)
    session = MagicMock()
    session.get = MagicMock(return_value=cm)

    assert await async_fetch_justetf_daily_history(session, "BAD") is None
    res = await async_fetch_justetf_daily_history(session, "IE00B4L5Y983")
    assert res is not None
    assert res["source"] == "justetf"
    assert res["currency"] == "EUR"
    assert res["daily_closes"] == {"2026-12-19": 110.25, "2026-12-20": 111.5}


@pytest.mark.asyncio
async def test_portfolio_history_refreshes_legacy_null_and_prefers_justetf() -> None:
    """Legacy Yahoo-429 null cache entries without tried_justetf trigger JustETF refetch."""
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock, patch

    from custom_components.finance_hub import history_backfill

    saved: dict = {}

    class _FakeStore:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        async def async_load(self) -> dict:
            return {
                "IE00B4L5Y983": {
                    "updated_at": datetime.now(UTC).isoformat(),
                    "data": None,
                }
            }

        async def async_save(self, data: dict) -> None:
            saved.update(data)

    justetf_mock = AsyncMock(
        return_value={
            "symbol": "IE00B4L5Y983",
            "name": "",
            "currency": "EUR",
            "source": "justetf",
            "daily_closes": {"2026-12-20": 100.0, "2026-12-21": 102.0},
        }
    )
    yahoo_mock = AsyncMock(return_value=None)
    with (
        patch("custom_components.finance_hub.mariadb_kv.HubStore", _FakeStore),
        patch(
            "homeassistant.helpers.aiohttp_client.async_get_clientsession",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.finance_hub.providers.yahoo.async_fetch_justetf_daily_history",
            justetf_mock,
        ),
        patch(
            "custom_components.finance_hub.providers.yahoo.async_fetch_yahoo_daily_history",
            yahoo_mock,
        ),
    ):
        hist, _ = await history_backfill.async_build_yahoo_portfolio_history(
            MagicMock(),
            [{"isin": "IE00B4L5Y983", "market_value": 1020.0}],
        )
    justetf_mock.assert_awaited_once()
    yahoo_mock.assert_not_awaited()
    assert len(hist) == 2
    assert hist[0]["source"] == "market_reconstructed"
    assert saved["IE00B4L5Y983"]["tried_justetf"] is True
