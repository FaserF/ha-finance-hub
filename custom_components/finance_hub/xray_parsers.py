"""Heuristic metadata and HTML table parser helpers for Security X-Ray."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any

_COUNTRY_TO_REGION = {
    "United States": "Amerika",
    "USA": "Amerika",
    "Canada": "Amerika",
    "Brazil": "Amerika",
    "Mexico": "Amerika",
    "Germany": "Europa",
    "United Kingdom": "Europa",
    "France": "Europa",
    "Switzerland": "Europa",
    "Netherlands": "Europa",
    "Ireland": "Europa",
    "Spain": "Europa",
    "Italy": "Europa",
    "Sweden": "Europa",
    "Denmark": "Europa",
    "Japan": "Asien",
    "China": "Asien",
    "Taiwan": "Asien",
    "India": "Asien",
    "South Korea": "Asien",
    "Australia": "Asien-Pazifik",
    "Global": "Global",
    "Other": "Sonstige",
}


_STOCK_ISIN_GEO: dict[str, tuple[str, str, str]] = {
    "US": ("United States", "Amerika", "USD"),
    "CA": ("Canada", "Amerika", "CAD"),
    "DE": ("Germany", "Europa", "EUR"),
    "FR": ("France", "Europa", "EUR"),
    "NL": ("Netherlands", "Europa", "EUR"),
    "IE": ("Ireland", "Europa", "EUR"),
    "IT": ("Italy", "Europa", "EUR"),
    "ES": ("Spain", "Europa", "EUR"),
    "CH": ("Switzerland", "Europa", "CHF"),
    "GB": ("United Kingdom", "Europa", "GBP"),
    "JP": ("Japan", "Asien", "JPY"),
}

_STOCK_T212_SUFFIX_GEO: tuple[tuple[str, tuple[str, str, str]], ...] = (
    ("_US_EQ", ("United States", "Amerika", "USD")),
    ("_UK_EQ", ("United Kingdom", "Europa", "GBP")),
    ("_CH_EQ", ("Switzerland", "Europa", "CHF")),
    ("_CA_EQ", ("Canada", "Amerika", "CAD")),
    ("_DE_EQ", ("Germany", "Europa", "EUR")),
    ("_NL_EQ", ("Netherlands", "Europa", "EUR")),
    ("_FR_EQ", ("France", "Europa", "EUR")),
    ("_ES_EQ", ("Spain", "Europa", "EUR")),
    ("_IT_EQ", ("Italy", "Europa", "EUR")),
)


def _infer_stock_geo(pos: dict[str, Any], default_currency: str) -> tuple[str, str, str]:
    isin = str(pos.get("isin") or "").strip().upper()
    if len(isin) >= 2 and isin[:2] in _STOCK_ISIN_GEO:
        return _STOCK_ISIN_GEO[isin[:2]]
    ticker = str(pos.get("ticker") or pos.get("symbol") or "").strip().upper()
    for suffix, geo in _STOCK_T212_SUFFIX_GEO:
        if ticker.endswith(suffix):
            return geo
    return ("Sonstige", "Global", default_currency)


def _heuristic_metadata(pos: dict[str, Any]) -> dict[str, Any]:
    """Build deterministic fallback X-Ray metadata from asset class and name."""
    name = str(pos.get("name") or "").lower()
    asset_class = str(pos.get("asset_class") or "other").lower()
    currency = str(pos.get("currency") or "EUR")

    if (
        "gold" in name
        or "silver" in name
        or "silber" in name
        or "xtrackers ie physical" in name
    ):
        return {
            "asset_class_label": "Rohstoffe / Edelmetalle",
            "regions": {"Global": 100.0},
            "countries": {"Global": 100.0},
            "sectors": {"Edelmetalle": 100.0},
            "currencies": {"USD": 100.0},
            "volatility_1y": 14.5,
            "ter": 0.0,
            "top_holdings": [],
            "source": "heuristic",
        }
    if asset_class == "crypto":
        return {
            "asset_class_label": "Währungen / Krypto",
            "regions": {"Global": 100.0},
            "countries": {"Global": 100.0},
            "sectors": {"Kryptowährungen": 100.0},
            "currencies": {currency: 100.0},
            "volatility_1y": 55.0,
            "ter": 0.0,
            "top_holdings": [],
            "source": "heuristic",
        }
    if asset_class == "etf":
        regions = {"Global": 100.0}
        if "europe" in name or "europa" in name or "stoxx" in name or "dax" in name:
            regions = {"Europa": 100.0}
        elif "usa" in name or "s&p" in name or "nasdaq" in name or "america" in name:
            regions = {"Amerika": 100.0}
        elif "em" in name or "emerging" in name or "asia" in name:
            regions = {"Asien / EM": 100.0}
        return {
            "asset_class_label": "ETFs",
            "regions": regions,
            "countries": {"Global": 100.0},
            "sectors": {"Breit gestreut": 100.0},
            "currencies": {currency: 100.0},
            "volatility_1y": 16.0,
            "ter": None,
            "top_holdings": [],
            "source": "heuristic",
        }
    if asset_class == "stock":
        country, region, stock_curr = _infer_stock_geo(pos, currency)
        return {
            "asset_class_label": "Aktien",
            "regions": {region: 100.0},
            "countries": {country: 100.0},
            "sectors": {"Einzelaktien": 100.0},
            "currencies": {stock_curr: 100.0},
            "volatility_1y": 25.0,
            "ter": 0.0,
            "top_holdings": [],
            "source": "heuristic",
        }
    return {
        "asset_class_label": "Sonstige",
        "regions": {"Sonstige": 100.0},
        "countries": {"Sonstige": 100.0},
        "sectors": {"Sonstige": 100.0},
        "currencies": {currency: 100.0},
        "volatility_1y": 12.0,
        "ter": None,
        "top_holdings": [],
        "source": "heuristic",
    }


class _TableExtractor(HTMLParser):
    """Lightweight stdlib HTML parser extracting heading -> table rows."""

    def __init__(self) -> None:
        super().__init__()
        self.sections: list[tuple[str, list[list[str]]]] = []
        self._in_heading = False
        self._heading_buf: list[str] = []
        self._current_heading = ""
        self._in_table = False
        self._current_rows: list[list[str]] = []
        self._current_row: list[str] = []
        self._in_cell = False
        self._cell_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("h2", "h3", "h4"):
            self._in_heading = True
            self._heading_buf = []
        elif tag == "table":
            self._in_table = True
            self._current_rows = []
        elif tag == "tr" and self._in_table:
            self._current_row = []
        elif tag in ("td", "th") and self._in_table:
            self._in_cell = True
            self._cell_buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("h2", "h3", "h4") and self._in_heading:
            self._in_heading = False
            self._current_heading = " ".join("".join(self._heading_buf).split())
        elif tag in ("td", "th") and self._in_cell:
            self._in_cell = False
            self._current_row.append(" ".join("".join(self._cell_buf).split()))
        elif tag == "tr" and self._in_table and self._current_row:
            self._current_rows.append(self._current_row)
            self._current_row = []
        elif tag == "table" and self._in_table:
            self._in_table = False
            if self._current_heading and self._current_rows:
                self.sections.append((self._current_heading, self._current_rows))

    def handle_data(self, data: str) -> None:
        if self._in_heading:
            self._heading_buf.append(data)
        elif self._in_cell:
            self._cell_buf.append(data)


def _parse_justetf_table(parser: _TableExtractor, heading_kw: str) -> dict[str, float]:
    """Extract percentage breakdown table near a heading on JustETF profile."""
    result: dict[str, float] = {}
    for heading, rows in parser.sections:
        if heading_kw.lower() in heading.lower():
            for cols in rows:
                if len(cols) >= 2:
                    label = cols[0]
                    m = re.search(r"([0-9]+[.,][0-9]+|[0-9]+)\s*%", cols[-1])
                    if label and m:
                        val = float(m.group(1).replace(",", "."))
                        if val > 0:
                            result[label] = round(val, 2)
            if result:
                break
    return result
