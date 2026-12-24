"""Macroeconomic & interest rate client (ECB, Bundesbank, Eurostat, optional Destatis)."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .mariadb_kv import HubStore

_LOGGER = logging.getLogger(__name__)

ECB_SERIES: dict[str, str] = {
    "ecb_deposit_rate": "https://data-api.ecb.europa.eu/service/data/FM/B.U2.EUR.4F.KR.DFR.LEV?lastNObservations=1&format=jsondata",
    "ecb_main_refinancing_rate": "https://data-api.ecb.europa.eu/service/data/FM/B.U2.EUR.4F.KR.MRR_FR.LEV?lastNObservations=1&format=jsondata",
    "ecb_marginal_lending_rate": "https://data-api.ecb.europa.eu/service/data/FM/B.U2.EUR.4F.KR.MLF.LEV?lastNObservations=1&format=jsondata",
    "euribor_3m": "https://data-api.ecb.europa.eu/service/data/FM/M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA?lastNObservations=1&format=jsondata",
    "euribor_12m": "https://data-api.ecb.europa.eu/service/data/FM/M.U2.EUR.RT.MM.EURIBOR1YD_.HSTA?lastNObservations=1&format=jsondata",
    "ester_rate": "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT?lastNObservations=1&format=jsondata",
    "ecb_eur_usd": "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?lastNObservations=1&format=jsondata",
    "ecb_eur_chf": "https://data-api.ecb.europa.eu/service/data/EXR/D.CHF.EUR.SP00.A?lastNObservations=1&format=jsondata",
    "ea_10y_aaa_yield": "https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y?lastNObservations=1&format=jsondata",
    "ecb_de_hicp": "https://data-api.ecb.europa.eu/service/data/ICP/M.DE.N.000000.4.ANR?lastNObservations=1&format=jsondata",
}

BUNDESBANK_SERIES: dict[str, str] = {
    "bundesbank_tagesgeld_rate": "https://api.statistiken.bundesbank.de/rest/data/BBIM1/M.DE.B.L21.A.R.A.2250.EUR.N?lastNObservations=1&format=sdmx_json",
    "bundesbank_festgeld_1y_rate": "https://api.statistiken.bundesbank.de/rest/data/BBIM1/M.DE.B.L22.K.R.A.2250.EUR.N?lastNObservations=1&format=sdmx_json",
}

EUROSTAT_SERIES: dict[str, str] = {
    "eurostat_hicp_de": "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?geo=DE&coicop18=TOTAL&unit=RCH_A&lastTimePeriod=1",
    "eurostat_hicp_ea": "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?geo=EA20&coicop18=TOTAL&unit=RCH_A&lastTimePeriod=1",
    "eurostat_hicp_core_ea": "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?geo=EA20&coicop18=TOT_X_NRG_FOOD&unit=RCH_A&lastTimePeriod=1",
}

DESTATIS_VPI_URL = (
    "https://genesis.destatis.de/genesisWS/rest/2020/data/table"
    "?name=61111-0001&area=all&compress=false&language=de"
)


def parse_ecb_sdmx_value(payload: dict[str, Any]) -> tuple[float | None, str]:
    """Extract latest numeric observation and period from ECB SDMX-JSON."""
    try:
        series = payload["dataSets"][0]["series"]
        first = next(iter(series.values()))
        obs = first["observations"]
        latest_key = sorted(obs.keys(), key=int)[-1]
        val = round(float(obs[latest_key][0]), 4)
        periods = (
            payload.get("structure", {})
            .get("dimensions", {})
            .get("observation", [{}])[0]
            .get("values", [])
        )
        period = str(periods[int(latest_key)].get("id", "")) if periods else ""
        return val, period
    except (KeyError, IndexError, StopIteration, TypeError, ValueError):
        return None, ""


def parse_bundesbank_sdmx_value(payload: dict[str, Any]) -> tuple[float | None, str]:
    """Extract latest numeric observation and period from Bundesbank SDMX-JSON."""
    try:
        data_node = payload.get("data", {})
        series = data_node["dataSets"][0]["series"]
        first = next(iter(series.values()))
        obs = first["observations"]
        latest_key = sorted(obs.keys(), key=int)[-1]
        val = round(float(obs[latest_key][0]), 4)
        periods = (
            data_node.get("structure", {})
            .get("dimensions", {})
            .get("observation", [{}])[0]
            .get("values", [])
        )
        period = str(periods[int(latest_key)].get("id", "")) if periods else ""
        return val, period
    except (KeyError, IndexError, StopIteration, TypeError, ValueError):
        return None, ""


def parse_eurostat_value(payload: dict[str, Any]) -> tuple[float | None, str]:
    """Extract latest numeric value and time period from Eurostat JSON-stat 2.0."""
    try:
        values = payload.get("value") or {}
        if not values:
            return None, ""
        latest_key = sorted(values.keys(), key=int)[-1]
        val = round(float(values[latest_key]), 4)
        time_cat = (
            payload.get("dimension", {})
            .get("time", {})
            .get("category", {})
            .get("index", {})
        )
        period = next(iter(time_cat.keys()), "") if isinstance(time_cat, dict) else ""
        return val, str(period)
    except (KeyError, IndexError, StopIteration, TypeError, ValueError):
        return None, ""


def parse_destatis_vpi_yoy(payload: dict[str, Any]) -> tuple[float | None, str]:
    """Extract latest YoY VPI percentage from Destatis GENESIS 61111-0001 response."""
    try:
        content = str(payload.get("Object", {}).get("Content") or "")
        if not content:
            return None, ""
        # Match lines like "2026;November;121,5;+2,4;..." or "2026;11;..."
        matches = re.findall(
            r"^(20\d{2});([^;\n]+);([0-9]+,[0-9]+);([+-]?[0-9]+,[0-9]+)",
            content,
            flags=re.MULTILINE,
        )
        if not matches:
            return None, ""
        year, month, _idx, yoy = matches[-1]
        return round(float(yoy.replace(",", ".")), 2), f"{year}-{month.strip()}"
    except (TypeError, ValueError):
        return None, ""


class MacroDataClient:
    """Fetches and caches ECB, Bundesbank, Eurostat, and optional Destatis data."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize client with HubStore persistence (MariaDB when enabled)."""
        self.hass = hass
        self._store = HubStore(hass, 1, f"{DOMAIN}.macro_cache")
        self._cache: dict[str, Any] = {}
        self._loaded = False

    async def _fetch_json(
        self,
        url: str,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        session = async_get_clientsession(self.hass)
        req_headers = {"Accept": "application/json", **(headers or {})}
        try:
            async with session.get(
                url,
                headers=req_headers,
                timeout=12,
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    if isinstance(data, dict):
                        return data
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Macro fetch failed for %s: %s", url, err)
        return None

    async def async_get_macro_data(
        self,
        *,
        refresh_days: int = 7,
        destatis_token: str = "",
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Return cached or freshly fetched macroeconomic indicators."""
        if not self._loaded:
            stored = await self._store.async_load()
            if isinstance(stored, dict):
                self._cache = stored
            self._loaded = True

        now = datetime.now(UTC)
        ttl = timedelta(days=max(1, min(30, int(refresh_days or 7))))
        fetched_raw = self._cache.get("fetched_at")
        if not force_refresh and isinstance(fetched_raw, str):
            try:
                if now - datetime.fromisoformat(fetched_raw) < ttl and self._cache.get(
                    "values"
                ):
                    return dict(self._cache)
            except ValueError as _exc:
                logging.getLogger(__name__).debug(
                    "Ignored exception in macro_client.py: %s", _exc
                )

        values: dict[str, float] = dict(self._cache.get("values") or {})
        periods: dict[str, str] = dict(self._cache.get("periods") or {})
        sources: dict[str, str] = dict(self._cache.get("sources") or {})

        async def _pull_ecb(key: str, url: str) -> None:
            data = await self._fetch_json(url)
            if data:
                val, period = parse_ecb_sdmx_value(data)
                if val is not None:
                    values[key] = val
                    periods[key] = period
                    sources[key] = "ECB SDMX"

        async def _pull_bbk(key: str, url: str) -> None:
            data = await self._fetch_json(url)
            if data:
                val, period = parse_bundesbank_sdmx_value(data)
                if val is not None:
                    values[key] = val
                    periods[key] = period
                    sources[key] = "Deutsche Bundesbank SDMX"

        async def _pull_eurostat(key: str, url: str) -> None:
            data = await self._fetch_json(url)
            if data:
                val, period = parse_eurostat_value(data)
                if val is not None:
                    values[key] = val
                    periods[key] = period
                    sources[key] = "Eurostat"

        tasks: list[Any] = [
            *(_pull_ecb(k, u) for k, u in ECB_SERIES.items()),
            *(_pull_bbk(k, u) for k, u in BUNDESBANK_SERIES.items()),
            *(_pull_eurostat(k, u) for k, u in EUROSTAT_SERIES.items()),
        ]

        if destatis_token.strip():

            async def _pull_destatis() -> None:
                tok = destatis_token.strip()
                hdrs = (
                    {"username": tok.split(":", 1)[0], "password": tok.split(":", 1)[1]}
                    if ":" in tok
                    else {"username": tok}
                )
                data = await self._fetch_json(DESTATIS_VPI_URL, headers=hdrs)
                if data:
                    val, period = parse_destatis_vpi_yoy(data)
                    if val is not None:
                        values["destatis_vpi_de"] = val
                        periods["destatis_vpi_de"] = period
                        sources["destatis_vpi_de"] = "Destatis GENESIS"

            tasks.append(_pull_destatis())

        await asyncio.gather(*tasks, return_exceptions=True)

        # Canonical German inflation (Destatis VPI -> Eurostat DE HICP -> ECB DE HICP)
        if "destatis_vpi_de" in values:
            values["de_inflation_rate"] = values["destatis_vpi_de"]
            periods["de_inflation_rate"] = periods.get("destatis_vpi_de", "")
            sources["de_inflation_rate"] = "Destatis GENESIS (VPI)"
        elif "eurostat_hicp_de" in values:
            values["de_inflation_rate"] = values["eurostat_hicp_de"]
            periods["de_inflation_rate"] = periods.get("eurostat_hicp_de", "")
            sources["de_inflation_rate"] = "Eurostat (DE HICP)"
        elif "ecb_de_hicp" in values:
            values["de_inflation_rate"] = values["ecb_de_hicp"]
            periods["de_inflation_rate"] = periods.get("ecb_de_hicp", "")
            sources["de_inflation_rate"] = "ECB (DE HICP)"

        self._cache = {
            "fetched_at": now.isoformat(),
            "refresh_days": int(refresh_days or 7),
            "values": values,
            "periods": periods,
            "sources": sources,
        }
        await self._store.async_save(self._cache)
        return dict(self._cache)


def build_macro_sensor_descriptions(desc_cls: type[Any]) -> tuple[Any, ...]:
    """Build curated macroeconomic sensor descriptions for Finance & Banking Hub."""
    return (
        desc_cls(
            key="macro_ecb_deposit_rate",
            name="ECB Deposit Rate (Leitzins)",
            icon="mdi:bank",
            native_unit_of_measurement="%",
            entity_registry_enabled_default=True,
            value_fn=lambda d: (
                (d.get("macro") or {}).get("values", {}).get("ecb_deposit_rate")
            ),
            attrs_fn=lambda d: {
                "main_refinancing_rate": (d.get("macro") or {})
                .get("values", {})
                .get("ecb_main_refinancing_rate"),
                "marginal_lending_rate": (d.get("macro") or {})
                .get("values", {})
                .get("ecb_marginal_lending_rate"),
                "ester_rate": (d.get("macro") or {})
                .get("values", {})
                .get("ester_rate"),
                "euribor_3m": (d.get("macro") or {})
                .get("values", {})
                .get("euribor_3m"),
                "euribor_12m": (d.get("macro") or {})
                .get("values", {})
                .get("euribor_12m"),
                "period": (d.get("macro") or {})
                .get("periods", {})
                .get("ecb_deposit_rate"),
                "source": "ECB Data Portal (SDMX 2.1)",
            },
        ),
        desc_cls(
            key="macro_bundesbank_tagesgeld_rate",
            name="DE Tagesgeld Market Average",
            icon="mdi:piggy-bank-outline",
            native_unit_of_measurement="%",
            entity_registry_enabled_default=True,
            value_fn=lambda d: (
                (d.get("macro") or {})
                .get("values", {})
                .get("bundesbank_tagesgeld_rate")
            ),
            attrs_fn=lambda d: {
                "festgeld_1y_avg": (d.get("macro") or {})
                .get("values", {})
                .get("bundesbank_festgeld_1y_rate"),
                "user_weighted_cash_rate": (d.get("portfolio") or {}).get(
                    "weighted_cash_interest_rate"
                ),
                "spread_vs_market": (d.get("portfolio") or {}).get(
                    "tagesgeld_spread_vs_bundesbank"
                ),
                "period": (d.get("macro") or {})
                .get("periods", {})
                .get("bundesbank_tagesgeld_rate"),
                "source": "Deutsche Bundesbank SDMX",
            },
        ),
        desc_cls(
            key="macro_de_inflation_rate",
            name="Germany Inflation (VPI / HICP)",
            icon="mdi:trending-up",
            native_unit_of_measurement="%",
            entity_registry_enabled_default=True,
            value_fn=lambda d: (
                (d.get("macro") or {}).get("values", {}).get("de_inflation_rate")
            ),
            attrs_fn=lambda d: {
                "eurozone_hicp": (d.get("macro") or {})
                .get("values", {})
                .get("eurostat_hicp_ea"),
                "eurozone_core_hicp": (d.get("macro") or {})
                .get("values", {})
                .get("eurostat_hicp_core_ea"),
                "destatis_vpi_de": (d.get("macro") or {})
                .get("values", {})
                .get("destatis_vpi_de"),
                "period": (d.get("macro") or {})
                .get("periods", {})
                .get("de_inflation_rate"),
                "source": (d.get("macro") or {})
                .get("sources", {})
                .get("de_inflation_rate"),
            },
        ),
        desc_cls(
            key="macro_euribor_3m",
            name="EURIBOR 3M",
            icon="mdi:finance",
            native_unit_of_measurement="%",
            entity_registry_enabled_default=True,
            value_fn=lambda d: (
                (d.get("macro") or {}).get("values", {}).get("euribor_3m")
            ),
            attrs_fn=lambda d: {
                "euribor_12m": (d.get("macro") or {})
                .get("values", {})
                .get("euribor_12m"),
                "ea_10y_aaa_yield": (d.get("macro") or {})
                .get("values", {})
                .get("ea_10y_aaa_yield"),
                "period": (d.get("macro") or {}).get("periods", {}).get("euribor_3m"),
                "source": "ECB Data Portal (SDMX 2.1)",
            },
        ),
        desc_cls(
            key="macro_ecb_eur_usd",
            name="ECB EUR/USD Reference Rate",
            icon="mdi:currency-usd",
            entity_registry_enabled_default=True,
            value_fn=lambda d: (
                (d.get("macro") or {}).get("values", {}).get("ecb_eur_usd")
            ),
            attrs_fn=lambda d: {
                "eur_chf": (d.get("macro") or {}).get("values", {}).get("ecb_eur_chf"),
                "period": (d.get("macro") or {}).get("periods", {}).get("ecb_eur_usd"),
                "source": "ECB Data Portal (SDMX 2.1)",
            },
        ),
    )
