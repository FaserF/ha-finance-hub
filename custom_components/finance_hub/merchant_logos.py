"""Local server-cached merchant favicon logos & DE/EN everyday category suggestions."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING

from aiohttp import web
from homeassistant.helpers.aiohttp_client import async_get_clientsession

try:
    from homeassistant.components.http import HomeAssistantView
except ImportError:  # pragma: no cover - test stub environment

    class HomeAssistantView:  # type: ignore[no-redef]
        url = ""
        name = ""
        requires_auth = True

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
_SAFE_SLUG_RE = re.compile(r"^[a-z0-9._-]{3,80}$")

# Keyword -> domain for domain-only favicon caching (zero transaction data leaves host).
MERCHANT_DOMAINS: tuple[tuple[str, str], ...] = (
    ("congstar", "congstar.de"), ("telekom", "telekom.de"), ("vodafone", "vodafone.de"),
    ("o2 ", "o2online.de"), ("telefonica", "o2online.de"), ("1&1", "1und1.de"),
    ("pyur", "pyur.com"), ("aldi talk", "alditalk.de"), ("fraenk", "fraenk.de"),
    ("netflix", "netflix.com"), ("spotify", "spotify.com"), ("tidal", "tidal.com"),
    ("disney", "disneyplus.com"), ("dazn", "dazn.com"), ("youtube", "youtube.com"),
    ("audible", "audible.de"), ("deezer", "deezer.com"), ("apple", "apple.com"),
    ("amazon", "amazon.de"), ("sky ", "sky.de"), ("crunchyroll", "crunchyroll.com"),
    ("twitch", "twitch.tv"), ("patreon", "patreon.com"), ("spiegel", "spiegel.de"),
    ("rundfunk", "rundfunkbeitrag.de"), ("beitragsservice", "rundfunkbeitrag.de"),
    ("anthropic", "anthropic.com"), ("openai", "openai.com"), ("github", "github.com"),
    ("google", "google.com"), ("microsoft", "microsoft.com"), ("adobe", "adobe.com"),
    ("dropbox", "dropbox.com"), ("proton", "proton.me"), ("1password", "1password.com"),
    ("bitwarden", "bitwarden.com"), ("hetzner", "hetzner.com"), ("netcup", "netcup.de"),
    ("ionos", "ionos.de"), ("cloudflare", "cloudflare.com"), ("todoist", "todoist.com"),
    ("allianz", "allianz.de"), ("huk", "huk.de"), ("axa", "axa.de"),
    ("ergo", "ergo.de"), ("debeka", "debeka.de"), ("devk", "devk.de"),
    ("getsafe", "hellogetsafe.com"), ("techniker", "tk.de"), ("barmer", "barmer.de"),
    ("aok", "aok.de"), ("dak", "dak.de"), ("vattenfall", "vattenfall.de"),
    ("e.on", "eon.de"), ("enbw", "enbw.com"), ("tibber", "tibber.com"),
    ("yello", "yello.de"), ("vonovia", "vonovia.de"), ("deutsche bahn", "bahn.de"),
    ("db vertrieb", "bahn.de"), ("bahncard", "bahn.de"), ("flixbus", "flixbus.de"),
    ("adac", "adac.de"), ("bvg", "bvg.de"), ("mcfit", "mcfit.com"), ("fitx", "fitx.de"),
    ("urban sports", "urbansportsclub.com"), ("paypal", "paypal.com"), ("klarna", "klarna.com"),
    ("zalando", "zalando.de"), ("ikea", "ikea.com"), ("rewe", "rewe.de"),
    ("edeka", "edeka.de"), ("aldi", "aldi-nord.de"), ("lidl", "lidl.de"),
    ("penny", "penny.de"), ("kaufland", "kaufland.de"), ("netto", "netto-online.de"),
    ("dm-drogerie", "dm.de"), ("rossmann", "rossmann.de"), ("lieferando", "lieferando.de"),
    ("wolt", "wolt.com"), ("mcdonald", "mcdonalds.com"), ("starbucks", "starbucks.de"),
    ("booking.com", "booking.com"), ("airbnb", "airbnb.de"), ("lufthansa", "lufthansa.com"),
    ("ebay", "ebay.de"), ("kleinanzeigen", "kleinanzeigen.de"), ("mediamarkt", "mediamarkt.de"),
    ("saturn", "saturn.de"), ("hornbach", "hornbach.de"), ("bauhaus", "bauhaus.info"),
    ("obi ", "obi.de"), ("shell", "shell.de"), ("aral", "aral.de"), ("esso", "esso.de"),
    ("steam", "steampowered.com"), ("dhl", "dhl.de"), ("uber", "uber.com"),
    ("trade republic", "traderepublic.com"), ("scalable", "scalable.capital"),
    ("ing-diba", "ing.de"), ("consors", "consorsbank.de"), ("comdirect", "comdirect.de"),
    ("dkb", "dkb.de"), ("sparkasse", "sparkasse.de"), ("n26", "n26.com"),
)
_ALLOWED_DOMAINS = {domain for _, domain in MERCHANT_DOMAINS}

_EVERYDAY_EXPENSE: dict[str, tuple[str, ...]] = {
    "Groceries": ("lebensmittel", "einkauf", "supermarkt", "bäcker", "brot", "gemüse", "obst", "groceries", "bakery", "market"),
    "Dining": ("essen", "mittag", "abendessen", "frühstück", "kaffee", "coffee", "pizza", "burger", "bar", "restaurant", "lieferdienst", "cafe", "lunch", "dinner"),
    "Transport": ("bus", "bahn", "zug", "ticket", "fahrkarte", "parken", "parking", "uber", "tanken", "benzin", "diesel", "fuel", "train", "metro"),
    "Health": ("arzt", "zahnarzt", "apotheke", "rezept", "therapie", "doctor", "dentist", "pharmacy", "medicine"),
    "Shopping": ("kleidung", "schuhe", "jacke", "laptop", "handy", "shoes", "clothes", "electronics", "furniture"),
    "Leisure": ("kino", "konzert", "urlaub", "flug", "hotel", "museum", "sport", "fitness", "gym", "cinema", "flight", "holiday"),
    "Housing": ("miete", "strom", "gas", "internet", "rent", "electricity", "heating"),
    "Insurance": ("versicherung", "haftpflicht", "hausrat", "kfz", "insurance"),
    "Subscriptions": ("abo", "streaming", "cloud", "vpn", "software", "subscription"),
    "Investments": ("etf", "aktie", "sparplan", "krypto", "bitcoin", "savings", "depot"),
}
_EVERYDAY_INCOME: dict[str, tuple[str, ...]] = {
    "Salary": ("gehalt", "lohn", "bonus", "salary", "payroll", "wage"),
    "Side Income & Sales": ("verkauf", "flohmarkt", "honorar", "freelance", "sale"),
    "Other Income": ("erstattung", "pfand", "cashback", "refund", "dividende", "zinsen"),
}


def resolve_merchant_domain(name: str) -> str | None:
    """Return canonical domain for a known merchant name, or None."""
    low = str(name or "").lower()
    for kw, domain in MERCHANT_DOMAINS:
        if kw in low:
            return domain
    return None


def suggest_everyday_category(text: str, tx_type: str = "expense") -> str | None:
    """Suggest a category from everyday DE/EN words for manual transaction/contract entry."""
    low = str(text or "").strip().lower()
    if not low:
        return None
    table = _EVERYDAY_INCOME if tx_type == "income" else _EVERYDAY_EXPENSE
    best: tuple[int, str] | None = None
    for cat, words in table.items():
        for w in words:
            if w in low:
                cand = (len(w), cat)
                if best is None or cand[0] > best[0]:
                    best = cand
    return best[1] if best else None


class FinanceHubLogoView(HomeAssistantView):
    """Serve locally cached merchant favicons (domain-only fetch, zero tx data sent)."""

    url = "/api/finance_hub/logo/{slug}"
    name = "api:finance_hub:logo"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._cache_dir = Path(hass.config.path(".storage", "finance_hub_logos"))

    async def get(self, _request: web.Request, slug: str) -> web.Response:
        domain = slug.lower().strip()
        if not _SAFE_SLUG_RE.match(domain) or domain not in _ALLOWED_DOMAINS:
            return web.Response(status=404)
        cache_file = self._cache_dir / f"{domain}.ico"
        if cache_file.exists():
            data = await self._hass.async_add_executor_job(cache_file.read_bytes)
            return web.Response(
                body=data,
                content_type="image/x-icon",
                headers={"Cache-Control": "public, max-age=604800"},
            )
        try:
            session = async_get_clientsession(self._hass)
            async with session.get(
                f"https://{domain}/favicon.ico", timeout=5
            ) as resp:
                if resp.status == 200 and resp.content_type.startswith("image/"):
                    data = await resp.read()
                    if 0 < len(data) <= 262144:
                        def _write() -> None:
                            self._cache_dir.mkdir(parents=True, exist_ok=True)
                            cache_file.write_bytes(data)

                        await self._hass.async_add_executor_job(_write)
                        return web.Response(
                            body=data,
                            content_type=resp.content_type,
                            headers={"Cache-Control": "public, max-age=604800"},
                        )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Logo fetch failed for %s: %s", domain, err)
        return web.Response(status=404)


def build_logo_url(name: str, *, enabled: bool = True) -> str | None:
    """Return local authenticated logo URL for a known merchant if enabled."""
    if not enabled:
        return None
    domain = resolve_merchant_domain(name)
    return f"/api/finance_hub/logo/{domain}" if domain else None
