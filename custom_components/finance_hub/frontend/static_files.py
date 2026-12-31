"""Serve built FinTS Copilot frontend assets."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Final

from ..const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

STATIC_PATH: Final = Path(__file__).resolve().parent.parent / "static"
BRAND_PATH: Final = Path(__file__).resolve().parent.parent / "brand"
STATIC_URL: Final = f"/api/{DOMAIN}/static"
DATA_STATIC_SERVED: Final = f"{DOMAIN}_static_files_served"


async def async_setup_static_files(hass: HomeAssistant) -> None:
    """Register static path once per HA process if built assets exist."""
    if hass.http is None or DATA_STATIC_SERVED in hass.data:
        return
    has_static = await hass.async_add_executor_job(STATIC_PATH.is_dir)
    has_brand = await hass.async_add_executor_job(BRAND_PATH.is_dir)
    if not has_static and not has_brand:
        return
    from homeassistant.components.http import StaticPathConfig

    paths = []
    if has_static:
        paths.append(StaticPathConfig(STATIC_URL, str(STATIC_PATH), cache_headers=True))
    if has_brand:
        paths.append(
            StaticPathConfig(f"{STATIC_URL}/brand", str(BRAND_PATH), cache_headers=True)
        )
    await hass.http.async_register_static_paths(paths)
    hass.data[DATA_STATIC_SERVED] = True
