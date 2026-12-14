"""Embedded Copilot sidebar panel for FinTS."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Final

from homeassistant.core import callback

from . import static_files

if TYPE_CHECKING:
    from homeassistant.core import CALLBACK_TYPE, HomeAssistant

PANEL_URL_PATH: Final = "finance-hub"
PANEL_TITLE: Final = "Finance & Banking Hub"
PANEL_ICON: Final = "mdi:finance"
PANEL_ELEMENT: Final = "finance-hub-panel"
PANEL_ENTRY: Final = "finance-hub-panel.js"


def _panel_cache_key() -> str | None:
    entry = static_files.STATIC_PATH / "panel" / PANEL_ENTRY
    if not entry.is_file():
        return None
    return hashlib.sha256(entry.read_bytes()).hexdigest()[:16]


async def async_setup_panel(
    hass: HomeAssistant, *, show_in_sidebar: bool = True
) -> CALLBACK_TYPE:
    """Register embedded FinTS Copilot panel; returns cleanup callback."""
    cache_key = await hass.async_add_executor_job(_panel_cache_key)
    if cache_key is None:

        @callback
        def _noop() -> None:
            return None

        return _noop

    from homeassistant.components import frontend, panel_custom

    module_url = f"{static_files.STATIC_URL}/panel/{PANEL_ENTRY}?v={cache_key}"
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name=PANEL_ELEMENT,
        frontend_url_path=PANEL_URL_PATH,
        sidebar_title=PANEL_TITLE if show_in_sidebar else None,
        sidebar_icon=PANEL_ICON if show_in_sidebar else None,
        module_url=module_url,
        embed_iframe=True,
        require_admin=False,
    )

    @callback
    def _async_remove() -> None:
        frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)

    return _async_remove
