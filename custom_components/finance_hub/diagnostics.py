"""Diagnostics support for Finance & Banking Hub."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import FinTSDataUpdateCoordinator
from .helpers import ISSUE_KEYS_TO_REDACT, get_integration_version, mask_sensitive_data

_DIAG_REDACT_KEYS = ISSUE_KEYS_TO_REDACT - {"iban"}


def _scrub(data: Any, *, extra_keys: frozenset[str] = ISSUE_KEYS_TO_REDACT) -> Any:
    """Redact with HA's async_redact_data and apply deep credential/IBAN masking."""
    return mask_sensitive_data(
        async_redact_data(data, _DIAG_REDACT_KEYS),
        extra_sensitive_keys=extra_keys,
    )


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry with sensitive credentials redacted."""
    coordinator: FinTSDataUpdateCoordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )

    coordinator_data = coordinator.data if coordinator else None

    last_update = getattr(coordinator, "last_update", None) or getattr(
        coordinator, "_last_success", None
    )

    return {
        "integration_version": get_integration_version(hass),
        "entry_title": _scrub(
            {"title": entry.title}, extra_keys=ISSUE_KEYS_TO_REDACT | {"title"}
        )["title"],
        "entry_data": _scrub(dict(entry.data)),
        "entry_options": _scrub(dict(entry.options)),
        "coordinator_data": _scrub(coordinator_data) if coordinator_data else None,
        "last_update": (
            last_update.isoformat()
            if last_update is not None and hasattr(last_update, "isoformat")
            else None
        ),
        "last_update_success": coordinator.last_update_success
        if coordinator
        else False,
    }
