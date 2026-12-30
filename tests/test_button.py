"""Test button platform in ha-fints."""

from typing import Any
from unittest.mock import AsyncMock

from custom_components.finance_hub.button import FinTSSyncButton, async_setup_entry
from custom_components.finance_hub.const import DOMAIN
from custom_components.finance_hub.coordinator import FinTSDataUpdateCoordinator


async def test_button_setup_and_press(mock_hass: Any, mock_config_entry: Any) -> None:
    """Test button platform setup and press action."""
    coord = FinTSDataUpdateCoordinator(mock_hass, mock_config_entry)
    coord.async_request_refresh = AsyncMock()  # type: ignore[method-assign]
    mock_hass.data[DOMAIN] = {mock_config_entry.entry_id: coord}

    added: list[Any] = []
    await async_setup_entry(
        mock_hass, mock_config_entry, lambda entities: added.extend(entities)
    )
    assert len(added) == 1

    button = added[0]
    assert isinstance(button, FinTSSyncButton)
    assert button.name == "Sync Bank Data"

    await button.async_press()
    assert coord.async_request_refresh.called
    assert coord._force_full_sync is True


async def test_button_press_psd2_preserves_delta(
    mock_hass: Any, mock_config_entry: Any
) -> None:
    """Test PSD2/Enable Banking sync button does not force a full sync."""
    from custom_components.finance_hub.const import CONNECTION_TYPE_ENABLE_BANKING

    coord = FinTSDataUpdateCoordinator(mock_hass, mock_config_entry)
    coord.connection_type = CONNECTION_TYPE_ENABLE_BANKING
    coord._force_full_sync = False
    coord.async_request_refresh = AsyncMock()  # type: ignore[method-assign]
    mock_hass.data[DOMAIN] = {mock_config_entry.entry_id: coord}

    added: list[Any] = []
    await async_setup_entry(
        mock_hass, mock_config_entry, lambda entities: added.extend(entities)
    )
    await added[0].async_press()
    assert coord.async_request_refresh.called
    assert coord._force_full_sync is False
