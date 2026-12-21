"""Multi-source Security X-Ray & Portfolio Risk/Performance Engine for Wealth Hub."""

from __future__ import annotations

import logging
import math
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .providers.informer import async_resolve_informer

_LOGGER = logging.getLogger(__name__)

_XRAY_CACHE_TTL = timedelta(days=7)
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"
)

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
        return {
            "asset_class_label": "Aktien",
            "regions": {"Global": 100.0},
            "countries": {"Sonstige": 100.0},
            "sectors": {"Einzelaktien": 100.0},
            "currencies": {currency: 100.0},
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


class FinTSXRayEngine:
    """Fetches, caches, and aggregates X-Ray & Risk/Performance analytics in HA."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize X-Ray engine with persistent 7-day storage."""
        from .mariadb_kv import HubStore

        self.hass = hass
        self._store = HubStore(hass, 1, f"{DOMAIN}.xray_cache")
        self._cache: dict[str, dict[str, Any]] = {}
        self._loaded = False

    def is_xray_enabled(self) -> bool:
        """Return True if at least one X-Ray or Performance/Risk entity is enabled."""
        ent_reg = er.async_get(self.hass)
        for uid in (
            f"{DOMAIN}_hub_portfolio_xray",
            f"{DOMAIN}_hub_portfolio_performance_risk",
        ):
            eid = ent_reg.async_get_entity_id("sensor", DOMAIN, uid)
            if eid:
                entry = ent_reg.async_get(eid)
                if entry and entry.disabled_by is None:
                    return True
        return False

    async def _ensure_loaded(self) -> None:
        if not self._loaded:
            raw = await self._store.async_load()
            if isinstance(raw, dict):
                self._cache = raw
            self._loaded = True

    async def _fetch_justetf(self, isin: str) -> dict[str, Any] | None:
        """Fetch UCITS ETF breakdown from JustETF public profile page."""
        url = f"https://www.justetf.com/en/etf-profile.html?isin={isin}"
        try:
            session = async_get_clientsession(self.hass)
            async with session.get(
                url, headers={"User-Agent": _USER_AGENT}, timeout=12
            ) as resp:
                if resp.status != 200:
                    return None
                html = await resp.text()
        except Exception as err:
            _LOGGER.debug("JustETF fetch failed for %s: %s", isin, err)
            return None

        parser = _TableExtractor()
        parser.feed(html)
        countries = _parse_justetf_table(parser, "Countries")
        sectors = _parse_justetf_table(parser, "Sectors")
        holdings_map = _parse_justetf_table(parser, "Top 10 Holdings")
        if not countries and not sectors and not holdings_map:
            return None

        regions: dict[str, float] = {}
        for country, pct in countries.items():
            reg = _COUNTRY_TO_REGION.get(country, "Sonstige")
            regions[reg] = round(regions.get(reg, 0.0) + pct, 2)
        if not regions:
            regions = {"Global": 100.0}

        ter: float | None = None
        ter_m = re.search(r"TER[^%]{0,40}?([0-9]+[.,][0-9]+)\s*%", html, re.IGNORECASE)
        if ter_m:
            ter = float(ter_m.group(1).replace(",", "."))

        display_name = ""
        h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.IGNORECASE | re.DOTALL)
        if h1_m:
            raw_h1 = re.sub(r"<[^>]+>", " ", h1_m.group(1))
            display_name = " ".join(raw_h1.split())[:120]

        return {
            "asset_class_label": "ETFs",
            **({"display_name": display_name} if display_name else {}),
            "regions": regions,
            "countries": countries or {"Global": 100.0},
            "sectors": sectors or {"Breit gestreut": 100.0},
            "currencies": {"EUR/USD": 100.0},
            "volatility_1y": 15.5,
            "ter": ter,
            "top_holdings": [
                {"name": k, "weight_pct": v} for k, v in list(holdings_map.items())[:10]
            ],
            "source": "justetf",
        }

    async def _get_security_xray(self, pos: dict[str, Any]) -> dict[str, Any]:
        """Return cached or freshly fetched X-Ray metadata for a position."""
        isin = str(pos.get("isin") or pos.get("id") or "").upper().strip()
        fallback = _heuristic_metadata(pos)
        if not isin or not _ISIN_RE.match(isin):
            return fallback

        cached = self._cache.get(isin)
        if isinstance(cached, dict):
            ts_str = cached.get("updated_at")
            if isinstance(ts_str, str):
                try:
                    ts = datetime.fromisoformat(ts_str)
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=UTC)
                    if datetime.now(UTC) - ts < _XRAY_CACHE_TTL:
                        return {**fallback, **cached.get("data", {})}
                except ValueError:
                    pass

        fetched = await self._fetch_justetf(isin)
        if not fetched or fetched.get("ter") is None:
            try:
                inf = await async_resolve_informer(
                    async_get_clientsession(self.hass), isin
                )
                detail = inf.get("detail")
                if isinstance(detail, dict):
                    merged = {
                        **(fetched or {}),
                        **{k: v for k, v in detail.items() if v},
                    }
                    if detail.get("name") and not merged.get("display_name"):
                        merged["display_name"] = str(detail["name"]).strip()
                    fetched = merged
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Informer enrichment failed for %s: %s", isin, err)
        if fetched:
            self._cache[isin] = {
                "updated_at": datetime.now(UTC).isoformat(),
                "data": fetched,
            }
            return {**fallback, **fetched}
        return fallback

    def _aggregate_dim(
        self,
        items: list[tuple[dict[str, Any], dict[str, Any], float]],
        dim_key: str,
        total_val: float,
    ) -> list[dict[str, Any]]:
        """Aggregate a percentage breakdown dimension across weighted positions."""
        buckets: dict[str, float] = {}
        contribs: dict[str, list[dict[str, Any]]] = {}
        for pos, meta, pos_val in items:
            raw_map = meta.get(dim_key) or {"Sonstige": 100.0}
            if isinstance(raw_map, str):
                raw_map = {raw_map: 100.0}
            w_sum = sum(float(v) for v in raw_map.values()) or 100.0
            for label, pct in raw_map.items():
                alloc = pos_val * (float(pct) / w_sum)
                if alloc <= 0:
                    continue
                buckets[label] = buckets.get(label, 0.0) + alloc
                contribs.setdefault(label, []).append(
                    {
                        "name": pos.get("name"),
                        "isin": pos.get("isin") or pos.get("id"),
                        "value": round(alloc, 2),
                    }
                )
        out: list[dict[str, Any]] = []
        for label, val in sorted(buckets.items(), key=lambda x: x[1], reverse=True):
            pct_total = (val / total_val * 100.0) if total_val > 0 else 0.0
            top_c = sorted(
                contribs.get(label, []), key=lambda c: c["value"], reverse=True
            )[:8]
            out.append(
                {
                    "label": label,
                    "value": round(val, 2),
                    "pct": round(pct_total, 2),
                    "positions": top_c,
                }
            )
        return out

    def get_cached_display_names(self) -> dict[str, str]:
        """Return clean security display names resolved via JustETF / Informer cache."""
        out: dict[str, str] = {}
        for isin, entry in self._cache.items():
            if not isinstance(entry, dict):
                continue
            d = entry.get("data") or {}
            if isinstance(d, dict):
                nm = str(d.get("display_name") or d.get("name") or "").strip()
                if nm:
                    out[str(isin).upper()] = nm
        return out

    def _compute_performance_risk(
        self,
        positions: list[dict[str, Any]],
        snapshots: list[dict[str, Any]],
        ecb_deposit_rate: float,
    ) -> dict[str, Any]:
        """Compute TTWROR, IZF/MWR approximation, Volatility, Sharpe, Max Drawdown."""
        depot_vals = [
            (str(s.get("date") or ""), float(s.get("total_depot") or 0.0))
            for s in snapshots
            if float(s.get("total_depot") or 0.0) > 0
        ]
        depot_vals.sort(key=lambda x: x[0])

        total_val = sum(
            float(p.get("market_value") or p.get("value") or 0.0) for p in positions
        )
        total_pnl = sum(
            float(p.get("profit_loss") or p.get("pnl") or 0.0) for p in positions
        )
        cost_basis = total_val - total_pnl
        izf_pct = round((total_pnl / cost_basis * 100.0), 2) if cost_basis > 0 else 0.0

        returns: list[float] = []
        peak = 0.0
        max_dd = 0.0
        for i, (_, val) in enumerate(depot_vals):
            if val > peak:
                peak = val
            if peak > 0:
                dd = (peak - val) / peak * 100.0
                if dd > max_dd:
                    max_dd = dd
            if i > 0 and depot_vals[i - 1][1] > 0:
                returns.append((val - depot_vals[i - 1][1]) / depot_vals[i - 1][1])

        ttwror_pct = izf_pct
        cagr_pct = izf_pct
        if len(depot_vals) >= 2 and depot_vals[0][1] > 0:
            ttwror_pct = round(
                (depot_vals[-1][1] - depot_vals[0][1]) / depot_vals[0][1] * 100.0, 2
            )
            try:
                d0 = datetime.fromisoformat(depot_vals[0][0][:10])
                d1 = datetime.fromisoformat(depot_vals[-1][0][:10])
                days = max((d1 - d0).days, 1)
                if days >= 30:
                    ratio = depot_vals[-1][1] / depot_vals[0][1]
                    cagr_pct = round(((ratio ** (365.0 / days)) - 1.0) * 100.0, 2)
                else:
                    cagr_pct = ttwror_pct
            except ValueError:
                cagr_pct = ttwror_pct

        vol_pct = 0.0
        if len(returns) >= 2:
            mean_r = sum(returns) / len(returns)
            var = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
            vol_pct = round(math.sqrt(var) * math.sqrt(252) * 100.0, 2)

        sharpe = (
            round((ttwror_pct - ecb_deposit_rate) / vol_pct, 2) if vol_pct > 0 else 0.0
        )

        def _range_ret(days: int | None) -> float:
            if len(depot_vals) < 2:
                return izf_pct
            if days is None:
                return ttwror_pct
            cutoff = (datetime.now(UTC) - timedelta(days=days)).date().isoformat()
            subset = [v for d, v in depot_vals if d >= cutoff]
            if len(subset) >= 2 and subset[0] > 0:
                return round((subset[-1] - subset[0]) / subset[0] * 100.0, 2)
            return ttwror_pct

        return {
            "ttwror_pct": ttwror_pct,
            "cagr_pct": cagr_pct,
            "izf_pct": izf_pct,
            "volatility_pct": vol_pct,
            "volatility_1y_pct": vol_pct,
            "sharpe_ratio": sharpe,
            "max_drawdown_pct": round(max_dd, 2),
            "timeframes": {
                "1w": _range_ret(7),
                "1m": _range_ret(30),
                "ytd": _range_ret(datetime.now(UTC).timetuple().tm_yday),
                "1y": _range_ret(365),
                "max": izf_pct,
            },
        }

    async def async_compute(
        self,
        positions: list[dict[str, Any]],
        snapshots: list[dict[str, Any]],
        ecb_deposit_rate: float = 2.5,
        *,
        force_for_panel: bool = True,
        yahoo_history: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Compute full X-Ray & Risk/Performance payload (always enabled for the Hub panel)."""
        perf_series = (
            yahoo_history if yahoo_history and len(yahoo_history) >= 2 else snapshots
        )
        perf = self._compute_performance_risk(positions, perf_series, ecb_deposit_rate)
        if not force_for_panel and not self.is_xray_enabled():
            return {"enabled": False, "performance": perf}

        await self._ensure_loaded()
        enriched: list[tuple[dict[str, Any], dict[str, Any], float]] = []
        depots: set[str] = set()
        for pos in positions:
            val = float(pos.get("market_value") or pos.get("value") or 0.0)
            if val <= 0:
                continue
            meta = await self._get_security_xray(pos)
            src = str(
                pos.get("broker")
                or pos.get("source")
                or pos.get("bank_name")
                or "Depot"
            )
            depots.add(src)
            enriched.append((pos, meta, val))

        await self._store.async_save(self._cache)

        def _build_scope(
            scope_items: list[tuple[dict[str, Any], dict[str, Any], float]],
        ) -> dict[str, Any]:
            tot = sum(v for _, _, v in scope_items)
            vol_buckets: list[tuple[dict[str, Any], dict[str, Any], float]] = []
            for p, m, v in scope_items:
                vol = float(m.get("volatility_1y") or 15.0)
                bucket = (
                    "Niedrig (<10%)"
                    if vol < 10
                    else "Mittel (10-20%)"
                    if vol < 20
                    else "Erhöht (20-35%)"
                    if vol < 35
                    else "Hoch (>35%)"
                )
                vol_buckets.append((p, {**m, "vol_bucket": {bucket: 100.0}}, v))

            # Aggregate top underlying holdings across ETFs + direct stocks
            holding_buckets: dict[str, float] = {}
            ter_num = 0.0
            ter_den = 0.0
            for p, m, v in scope_items:
                if m.get("ter") is not None:
                    ter_num += v * float(m["ter"])
                    ter_den += v
                th = m.get("top_holdings") or []
                if th and str(p.get("asset_class") or "").lower() == "etf":
                    for h in th:
                        hn = str(h.get("name") or "").strip()
                        hw = float(h.get("weight_pct") or 0.0)
                        if hn and hw > 0:
                            holding_buckets[hn] = holding_buckets.get(hn, 0.0) + (
                                v * hw / 100.0
                            )
                else:
                    pn = str(p.get("name") or p.get("isin") or "").strip()
                    if pn:
                        holding_buckets[pn] = holding_buckets.get(pn, 0.0) + v
            top_holdings_out = [
                {
                    "name": name,
                    "value": round(val, 2),
                    "weight_pct": round((val / tot * 100.0) if tot > 0 else 0.0, 2),
                }
                for name, val in sorted(
                    holding_buckets.items(), key=lambda x: x[1], reverse=True
                )[:10]
            ]

            return {
                "total_value": round(tot, 2),
                "weighted_ter": round(ter_num / ter_den, 2) if ter_den > 0 else None,
                "top_holdings": top_holdings_out,
                "asset_classes": self._aggregate_dim(
                    [
                        (p, {**m, "ac": {m["asset_class_label"]: 100.0}}, v)
                        for p, m, v in scope_items
                    ],
                    "ac",
                    tot,
                ),
                "regions": self._aggregate_dim(scope_items, "regions", tot),
                "countries": self._aggregate_dim(scope_items, "countries", tot),
                "sectors": self._aggregate_dim(scope_items, "sectors", tot),
                "currencies": self._aggregate_dim(scope_items, "currencies", tot),
                "volatility": self._aggregate_dim(vol_buckets, "vol_bucket", tot),
            }

        by_depot: dict[str, Any] = {"all": _build_scope(enriched)}
        for dep in sorted(depots):
            sub = [
                t
                for t in enriched
                if str(
                    t[0].get("broker")
                    or t[0].get("source")
                    or t[0].get("bank_name")
                    or "Depot"
                )
                == dep
            ]
            by_depot[dep] = _build_scope(sub)

        perf = self._compute_performance_risk(positions, perf_series, ecb_deposit_rate)
        all_scope = by_depot["all"]
        return {
            "enabled": True,
            "depots": ["all", *sorted(depots)],
            "by_depot": by_depot,
            "weighted_ter": all_scope.get("weighted_ter"),
            "top_holdings": all_scope.get("top_holdings", []),
            "regions": all_scope.get("regions", []),
            "countries": all_scope.get("countries", []),
            "sectors": all_scope.get("sectors", []),
            "currencies": all_scope.get("currencies", []),
            "asset_classes": all_scope.get("asset_classes", []),
            "performance": perf,
        }
