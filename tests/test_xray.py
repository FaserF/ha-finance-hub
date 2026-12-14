"""Unit tests for Security X-Ray & Portfolio Risk/Performance Engine."""

from __future__ import annotations

from unittest.mock import MagicMock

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
