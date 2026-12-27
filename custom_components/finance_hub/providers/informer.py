"""Dynamic Finanzfluss Informer resolver for ETFs, stocks, crypto, and depots."""

from __future__ import annotations

import html as _html
import json
import logging
import re
from typing import Any
from urllib.parse import quote

import aiohttp

_LOGGER = logging.getLogger(__name__)

_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36"
)
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_NUXT_DATA_RE = re.compile(
    r'<script[^>]+id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE
)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.DOTALL | re.IGNORECASE)

INFORMER_BASE = "https://www.finanzfluss.de/informer"


def _deref_nuxt(
    arr: list[Any], idx: Any, depth: int = 0, seen: set[int] | None = None
) -> Any:
    """Dereference Nuxt 3 hydrated payload index graph safely."""
    if depth > 6 or not isinstance(idx, int) or idx < 0 or idx >= len(arr):
        return idx
    if seen is None:
        seen = set()
    if idx in seen:
        return None
    seen = seen | {idx}
    val = arr[idx]
    if isinstance(val, list):
        if len(val) >= 2 and val[0] in (
            "ShallowReactive",
            "Reactive",
            "Ref",
            "ShallowRef",
        ):
            return _deref_nuxt(arr, val[1], depth + 1, seen)
        return [_deref_nuxt(arr, x, depth + 1, seen) for x in val[:30]]
    if isinstance(val, dict):
        return {k: _deref_nuxt(arr, v, depth + 1, seen) for k, v in val.items()}
    return val


def _extract_breakdown_map(raw: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    if isinstance(raw, list):
        for entry in raw[:25]:
            if isinstance(entry, dict) and entry.get("name"):
                val = entry.get("weight") or entry.get("share") or entry.get("percentage") or entry.get("value")
                try:
                    if val is not None:
                        out[str(entry["name"])] = round(float(val), 2)
                except (TypeError, ValueError):
                    continue
    elif isinstance(raw, dict):
        for k, v in list(raw.items())[:25]:
            try:
                out[str(k)] = round(float(v), 2)
            except (TypeError, ValueError):
                continue
    return out


def parse_informer_html(html: str, url: str) -> dict[str, Any] | None:
    """Parse Finanzfluss Informer Nuxt SSR HTML into structured security metadata."""
    if not html:
        return None
    title_m = _TITLE_RE.search(html)
    raw_title = _html.unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else ""
    parts = [p.strip() for p in raw_title.split("|") if p.strip()]
    name = parts[0] if parts else raw_title
    isin = next((p for p in parts if _ISIN_RE.match(p)), "")
    if not isin:
        m_url = re.search(r"/([A-Z]{2}[A-Z0-9]{9}[0-9])/?$", url.upper())
        if m_url:
            isin = m_url.group(1)
    wkn = parts[2] if len(parts) >= 3 and len(parts[2]) == 6 else ""

    nuxt_m = _NUXT_DATA_RE.search(html)
    product: dict[str, Any] = {}
    top_holdings: list[dict[str, Any]] = []
    countries: dict[str, float] = {}
    sectors: dict[str, float] = {}
    regions: dict[str, float] = {}
    currencies: dict[str, float] = {}

    if nuxt_m:
        try:
            arr = json.loads(nuxt_m.group(1))
            if isinstance(arr, list):
                for item in arr:
                    if isinstance(item, dict) and (
                        "totalExpenseRatio" in item or "replicationMethod" in item
                    ):
                        cand = _deref_nuxt(arr, arr.index(item))
                        if isinstance(cand, dict) and (
                            not isin or str(cand.get("isin") or "").upper() == isin
                        ):
                            product = cand
                            break
                for item in arr:
                    if isinstance(item, dict):
                        for k, v in item.items():
                            if not isinstance(v, int):
                                continue
                            if k.startswith("hippoverse-top-10-holdings-"):
                                resolved = _deref_nuxt(arr, v)
                                if isinstance(resolved, list):
                                    for h in resolved[:10]:
                                        if isinstance(h, dict) and h.get("name"):
                                            top_holdings.append(
                                                {
                                                    "name": str(h["name"]),
                                                    "weight_pct": round(float(h.get("weight") or h.get("share") or 0.0), 2),
                                                }
                                            )
                            elif "countr" in k.lower() and not countries:
                                countries = _extract_breakdown_map(_deref_nuxt(arr, v))
                            elif "sector" in k.lower() and not sectors:
                                sectors = _extract_breakdown_map(_deref_nuxt(arr, v))
                            elif "region" in k.lower() and not regions:
                                regions = _extract_breakdown_map(_deref_nuxt(arr, v))
                            elif "currenc" in k.lower() and not currencies:
                                currencies = _extract_breakdown_map(_deref_nuxt(arr, v))
        except (ValueError, TypeError) as err:
            _LOGGER.debug("Finanzfluss Nuxt parse failed for %s: %s", url, err)

    ter_val = product.get("totalExpenseRatio")
    if ter_val is None:
        ter_m = re.search(
            r"(?:TER|Gesamtkostenquote)[^0-9]{0,30}([0-9]+[.,][0-9]+)\s*%", html, re.I
        )
        if ter_m:
            ter_val = float(ter_m.group(1).replace(",", "."))

    asset_type = (
        "etf"
        if "/etf/" in url.lower()
        else (
            "stock"
            if "/aktien/" in url.lower()
            else ("crypto" if "/krypto/" in url.lower() else "other")
        )
    )
    if not name and not product:
        return None

    return {
        "name": _html.unescape(str(product.get("name") or name or isin or "Unknown")).strip(),
        "isin": str(product.get("isin") or isin or ""),
        "wkn": str(product.get("wkn") or wkn or ""),
        "asset_type": asset_type,
        "url": url,
        "ter": round(float(ter_val), 2) if ter_val is not None else None,
        "fund_volume": product.get("fundVolume"),
        "replication": product.get("replicationMethod"),
        "distribution": (
            "Ausschüttend"
            if product.get("isDistributing") is True
            else ("Thesaurierend" if product.get("isDistributing") is False else None)
        ),
        "release_date": product.get("releaseDate"),
        "top_holdings": top_holdings,
        "countries": countries,
        "sectors": sectors,
        "regions": regions,
        "currencies": currencies,
        "source": "finanzfluss_informer",
    }


async def async_resolve_informer(
    session: aiohttp.ClientSession,
    query: str,
) -> dict[str, Any]:
    """Resolve a Finanzfluss Informer URL, ISIN, or search query into detail & candidates."""
    q = query.strip()
    if not q:
        return {"results": [], "detail": None}

    candidate_urls: list[str] = []
    if q.startswith("http://") or q.startswith("https://"):
        if "finanzfluss.de" in q:
            candidate_urls.append(q)
    elif _ISIN_RE.match(q.upper()):
        isin_low = q.lower()
        candidate_urls.extend(
            [
                f"{INFORMER_BASE}/etf/{isin_low}/",
                f"{INFORMER_BASE}/aktien/{isin_low}/",
            ]
        )

    for url in candidate_urls:
        try:
            async with session.get(
                url,
                headers={"User-Agent": _USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=12),
            ) as resp:
                if resp.status == 200:
                    html = await resp.text()
                    detail = parse_informer_html(html, str(resp.url))
                    if detail:
                        return {"results": [detail], "detail": detail}
        except aiohttp.ClientError as err:
            _LOGGER.debug("Informer fetch failed for %s: %s", url, err)

    # Attempt live search scrape on Finanzfluss Informer ETF/stock search pages
    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    link_re = re.compile(r'href="(/informer/(?:etf|aktien|krypto)/[a-z0-9\-]+/?)"[^>]*>([^<]{3,80})', re.I)
    for kind, label in (("etf", "ETF"), ("aktien", "Aktie"), ("krypto", "Krypto")):
        search_url = f"{INFORMER_BASE}/{kind}/?q={quote(q)}"
        try:
            async with session.get(
                search_url,
                headers={"User-Agent": _USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as resp:
                if resp.status == 200:
                    page_html = await resp.text()
                    for path, title in link_re.findall(page_html)[:6]:
                        full_url = f"https://www.finanzfluss.de{path}"
                        if full_url in seen_urls:
                            continue
                        seen_urls.add(full_url)
                        clean_title = _html.unescape(re.sub(r"\s+", " ", title)).strip()
                        isin_m = re.search(r"/([A-Z]{2}[A-Z0-9]{9}[0-9])/?$", path.upper())
                        results.append(
                            {
                                "name": clean_title,
                                "isin": isin_m.group(1) if isin_m else "",
                                "asset_type": "stock" if kind == "aktien" else ("crypto" if kind == "krypto" else "etf"),
                                "url": full_url,
                                "search_url": search_url,
                            }
                        )
        except aiohttp.ClientError as err:
            _LOGGER.debug("Informer search failed for %s: %s", search_url, err)
        if not results:
            results.append(
                {
                    "name": f"{q} ({label} Suche auf Finanzfluss)",
                    "asset_type": "stock" if kind == "aktien" else ("crypto" if kind == "krypto" else "etf"),
                    "url": search_url,
                    "search_url": search_url,
                }
            )
    slug = re.sub(r"[^a-z0-9]+", "-", q.lower()).strip("-")
    if slug and not any(r.get("asset_type") == "crypto" and slug in str(r.get("url") or "") for r in results):
        results.append({"name": f"{q} (Krypto-Profil)", "asset_type": "crypto", "url": f"{INFORMER_BASE}/krypto/{slug}/"})
    return {"results": results[:12], "detail": None}
