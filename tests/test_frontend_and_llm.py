"""Tests for FinTS Copilot frontend, WebSocket API, and guarded LLM API."""

from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.finance_hub import llm_api
from custom_components.finance_hub.frontend import (
    dashboard_bundle,
    panel,
    static_files,
)


async def test_static_files_idempotent(mock_hass, tmp_path: Path) -> None:
    """Static path registers once per HA process."""
    mock_hass.data = {}
    mock_hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *a: fn(*a))
    tmp_path.mkdir(exist_ok=True)
    mock_hass.http = MagicMock()
    mock_hass.http.async_register_static_paths = AsyncMock()
    http_mod = types.SimpleNamespace(StaticPathConfig=lambda *a, **kw: (a, kw))
    with (
        patch.dict(sys.modules, {"homeassistant.components.http": http_mod}),
        patch.object(static_files, "STATIC_PATH", tmp_path),
    ):
        await static_files.async_setup_static_files(mock_hass)
        await static_files.async_setup_static_files(mock_hass)
    assert mock_hass.http.async_register_static_paths.await_count == 1


async def test_panel_and_bundle_cache_keys(tmp_path: Path) -> None:
    """Cache key helpers return hash when built and None when missing."""
    with patch.object(static_files, "STATIC_PATH", tmp_path):
        assert panel._panel_cache_key() is None
        assert dashboard_bundle._bundle_url() is None
        (tmp_path / "panel").mkdir(parents=True)
        (tmp_path / "panel" / panel.PANEL_ENTRY).write_text(
            "console.log(1)", encoding="utf-8"
        )
        (tmp_path / "dashboard").mkdir(parents=True)
        (tmp_path / "dashboard" / "finance-hub.js").write_text(
            "console.log(2)", encoding="utf-8"
        )
        assert panel._panel_cache_key() is not None
        assert dashboard_bundle._bundle_url() is not None


async def test_llm_api_guarded(mock_hass) -> None:
    """LLM API skips cleanly on older HA."""
    mock_hass.data = {}
    with patch.object(llm_api, "_is_supported", return_value=False):
        assert await llm_api.async_setup_llm_api(mock_hass) is None
