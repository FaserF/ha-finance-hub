"""Diagnostics support for Finance & Banking Hub."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import FinTSDataUpdateCoordinator
from .helpers import ISSUE_KEYS_TO_REDACT, get_integration_version, mask_sensitive_data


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
        "entry_title": mask_sensitive_data(
            {"title": entry.title}, extra_sensitive_keys=ISSUE_KEYS_TO_REDACT | {"title"}
        )["title"],
        "entry_data": mask_sensitive_data(
            dict(entry.data), extra_sensitive_keys=ISSUE_KEYS_TO_REDACT
        ),
        "entry_options": mask_sensitive_data(
            dict(entry.options), extra_sensitive_keys=ISSUE_KEYS_TO_REDACT
        ),
        "coordinator_data": mask_sensitive_data(
            coordinator_data, extra_sensitive_keys=ISSUE_KEYS_TO_REDACT
        )
        if coordinator_data
        else None,
        "last_update": (
            last_update.isoformat()
            if last_update is not None and hasattr(last_update, "isoformat")
            else None
        ),
        "last_update_success": coordinator.last_update_success
        if coordinator
        else False,
    }
