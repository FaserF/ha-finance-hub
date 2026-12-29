"""Frontend bootstrap for FinTS Copilot."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from aiohttp import web
from homeassistant.core import callback

try:
    from homeassistant.components.http import HomeAssistantView
except ImportError:  # pragma: no cover - test stub environment

    class HomeAssistantView:  # type: ignore[no-redef]
        """Fallback base class when homeassistant.components.http is unavailable."""

        url = ""
        name = ""
        requires_auth = False


from ..const import DOMAIN
from ..merchant_logos import FinanceHubLogoView
from .dashboard_bundle import async_setup_dashboard_bundle
from .panel import async_setup_panel
from .standalone_pwa import async_setup_finance_standalone_pwa
from .static_files import async_setup_static_files

if TYPE_CHECKING:
    from homeassistant.core import CALLBACK_TYPE, HomeAssistant

DATA_FE_REFS = f"{DOMAIN}_fe_refs"
DATA_FE_UNLOAD = f"{DOMAIN}_fe_unload"
DATA_FE_LOCK = f"{DOMAIN}_fe_lock"
DATA_MANIFEST_REG = f"{DOMAIN}_manifest_registered"


class FinanceHubManifestView(HomeAssistantView):
    """Serve dedicated sub-scope Web App Manifest for /finance-hub PWA shortcut."""

    url = "/api/finance_hub/manifest.webmanifest"
    name = "api:finance_hub:manifest"
    requires_auth = False

    async def get(self, _request: web.Request) -> web.Response:
        """Return standalone PWA manifest targeting /finance-hub."""
        manifest = {
            "name": "Finance & Banking Hub",
            "short_name": "Finance Hub",
            "start_url": "/finance-hub?standalone=1",
            "scope": "/finance-hub",
            "display": "standalone",
            "background_color": "#111827",
            "theme_color": "#03a9f4",
            "icons": [
                {
                    "src": "/api/finance_hub/static/brand/icon.png",
                    "sizes": "256x256",
                    "type": "image/png",
                    "purpose": "any maskable",
                },
                {
                    "src": "/api/finance_hub/static/brand/icon@2x.png",
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "any maskable",
                },
            ],
        }
        return web.json_response(manifest, content_type="application/manifest+json")


async def async_setup_frontend(
    hass: HomeAssistant, *, show_in_sidebar: bool = True
) -> CALLBACK_TYPE:
    """Serialize ref-counted frontend setup across bank and hub entries."""
    components = getattr(getattr(hass, "config", None), "components", None)
    if not isinstance(components, set):

        @callback
        def _noop_mock() -> None:
            return None

        return _noop_mock

    lock = hass.data.setdefault(DATA_FE_LOCK, asyncio.Lock())
    async with lock:
        await async_setup_static_files(hass)
        if (
            not hass.data.get(DATA_MANIFEST_REG)
            and getattr(hass, "http", None) is not None
        ):
            hass.http.register_view(FinanceHubManifestView())
            hass.http.register_view(FinanceHubLogoView(hass))
            hass.data[DATA_MANIFEST_REG] = True
        await async_setup_finance_standalone_pwa(hass)
        if "frontend" not in components:

            @callback
            def _noop() -> None:
                return None

            return _noop

        refs = hass.data.get(DATA_FE_REFS, 0)
        if refs == 0:
            remove_panel = await async_setup_panel(
                hass, show_in_sidebar=show_in_sidebar
            )
            remove_bundle = await async_setup_dashboard_bundle(hass)

            @callback
            def _unload_shared() -> None:
                remove_bundle()
                remove_panel()

            hass.data[DATA_FE_UNLOAD] = _unload_shared

        hass.data[DATA_FE_REFS] = refs + 1

    @callback
    def _async_release() -> None:
        remaining = max(0, hass.data.get(DATA_FE_REFS, 1) - 1)
        hass.data[DATA_FE_REFS] = remaining
        if (
            remaining == 0
            and (unload := hass.data.pop(DATA_FE_UNLOAD, None)) is not None
        ):
            unload()

    return _async_release
