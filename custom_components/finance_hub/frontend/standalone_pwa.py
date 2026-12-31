"""Standalone PWA & configurable auth registration for Finance & Banking Hub."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from ..const import (
    CONF_CONNECTION_TYPE,
    CONF_PWA_ALLOWED_GROUPS,
    CONF_PWA_AUTH_MODE,
    CONNECTION_TYPE_HUB,
    DEFAULT_PWA_ALLOWED_GROUPS,
    DEFAULT_PWA_AUTH_MODE,
    DOMAIN,
)
from . import static_files

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _read_manifest_version() -> str:
    """Read integration version from manifest.json."""
    try:
        manifest_path = Path(__file__).resolve().parent.parent / "manifest.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        return str(data.get("version") or "2.2.8")
    except Exception:  # noqa: BLE001
        return "2.2.8"


def _find_hub_options(hass: HomeAssistant) -> dict[str, object]:
    """Read options from the Hub config entry, falling back to the first finance_hub entry."""
    entries = hass.config_entries.async_entries(DOMAIN)
    first_opts: dict[str, object] = {}
    for entry in entries:
        if entry.disabled_by is not None:
            continue
        opts = dict(entry.options or {})
        if not first_opts:
            first_opts = opts
        if dict(entry.data or {}).get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB:
            return opts
    return first_opts


def get_pwa_auth_mode(hass: HomeAssistant) -> str:
    """Return configured PWA auth mode (default: ingress_only)."""
    opts = _find_hub_options(hass)
    return str(opts.get(CONF_PWA_AUTH_MODE, DEFAULT_PWA_AUTH_MODE))


def get_pwa_allowed_groups(hass: HomeAssistant) -> tuple[str, ...]:
    """Return configured OIDC allowed groups tuple."""
    opts = _find_hub_options(hass)
    raw = str(opts.get(CONF_PWA_ALLOWED_GROUPS, DEFAULT_PWA_ALLOWED_GROUPS))
    return tuple(g.strip().lower() for g in raw.split(",") if g.strip())


async def async_setup_finance_standalone_pwa(hass: HomeAssistant) -> None:
    """Register /api/finance_hub/pwa/* standalone PWA endpoints when available."""
    try:
        from faserf_ha_templates.standalone_pwa import (
            StandalonePwaConfig,
            async_setup_standalone_pwa,
        )
    except ImportError:
        import logging

        logging.getLogger(__name__).debug(
            "faserf_ha_templates.standalone_pwa not installed; skipping standalone PWA routes"
        )
        return

    config = StandalonePwaConfig(
        domain=DOMAIN,
        title="Finance & Banking Hub",
        short_name="Finance Hub",
        element="finance-hub-panel",
        static_pwa_dir=static_files.STATIC_PATH / "pwa",
        entry_js="finance-hub-pwa.js",
        ws_prefix="finance_hub/",
        icon_192_url=f"{static_files.STATIC_URL}/brand/icon.png",
        icon_512_url=f"{static_files.STATIC_URL}/brand/icon@2x.png",
        get_auth_mode=get_pwa_auth_mode,
        get_allowed_groups=get_pwa_allowed_groups,
        theme_color="#03a9f4",
        background_color="#070a0f",
        version=_read_manifest_version(),
    )
    await async_setup_standalone_pwa(hass, config)
