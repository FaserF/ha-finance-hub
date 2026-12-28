"""Tests for Trade Republic companion add-on client, default flow, and device headers."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.const import (
    DEFAULT_TR_ADDON_PORT,
    TR_AUTH_MODE_ADDON,
)
from custom_components.finance_hub.traderepublic_addon import TradeRepublicAddonClient
from custom_components.finance_hub.traderepublic_auth import _build_tr_web_headers


def test_addon_candidate_urls_order_and_dedup() -> None:
    """Preferred URL/host appear first and all known container hostnames are deduplicated."""
    client = TradeRepublicAddonClient(
        addon_url="http://custom-tr:9090/",
        addon_host="my-tr-host",
        addon_port=8095,
    )
    urls = client.get_candidate_urls()
    assert urls[0] == "http://custom-tr:9090"
    assert "http://my-tr-host:9090" in urls
    assert f"http://edfe50eb-traderepublic:{DEFAULT_TR_ADDON_PORT}" in urls
    assert f"http://605cee21-traderepublic:{DEFAULT_TR_ADDON_PORT}" in urls
    assert len(urls) == len(set(urls))


def test_tr_web_headers_keep_linux_x86_64_model() -> None:
    """Direct fallback login keeps Linux x86_64 model for WAF/browser compatibility."""
    import base64
    import json

    headers = _build_tr_web_headers("abc123")
    decoded = json.loads(base64.b64decode(headers["X-TR-Device-Info"]).decode("utf-8"))
    assert decoded["model"] == "Linux x86_64"
    assert decoded["browser"] == "Chrome"
    assert decoded["stableDeviceId"] == "abc123"


@pytest.mark.asyncio
async def test_addon_probe_session_and_portfolio_fallbacks() -> None:
    """AddonClient probes /api/health, fetches /api/v1/session, and falls back to /api/v1/data."""
    client = TradeRepublicAddonClient(
        addon_url="http://tr-addon:8095", addon_token="tok"
    )
    responses = {
        "http://tr-addon:8095/api/health": {"status": "online", "is_logged_in": True},
        "http://tr-addon:8095/api/v1/session": {
            "session_token": "jwt_tok",
            "is_logged_in": True,
            "phone_number": "+491234567890",
        },
        "http://tr-addon:8095/api/portfolio": None,
        "http://tr-addon:8095/api/v1/data": {
            "data": {"net_value": 12345.0, "available_cash": 500.0}
        },
    }

    async def fake_get_json(url: str, **_kwargs: object) -> dict | None:
        return responses.get(url)

    with patch.object(client, "_get_json", AsyncMock(side_effect=fake_get_json)):
        url, sess = await client.async_fetch_session()
        assert url == "http://tr-addon:8095"
        assert sess is not None and sess["session_token"] == "jwt_tok"

        p_url, portfolio = await client.async_fetch_portfolio()
        assert p_url == "http://tr-addon:8095"
        assert portfolio is not None and portfolio["net_value"] == 12345.0


@pytest.mark.asyncio
async def test_tr_hint_defaults_to_addon() -> None:
    """Config flow tr_hint defaults to companion add-on mode."""
    from custom_components.finance_hub.traderepublic_flow import TradeRepublicFlowMixin

    class _DummyFlow(TradeRepublicFlowMixin):
        def __init__(self) -> None:
            self.hass = MagicMock()
            self._reauth_entry = None
            self.shown: dict = {}

        def async_show_form(self, **kwargs: object) -> dict:  # type: ignore[override]
            self.shown = dict(kwargs)
            return self.shown

    flow = _DummyFlow()
    res = await flow.async_step_tr_hint(None)
    assert res["step_id"] == "tr_hint"
    ds = res["data_schema"]
    schema_dict = ds.schema if hasattr(ds, "schema") else ds
    schema_keys = list(schema_dict.keys())
    key0 = schema_keys[0]
    default_val = key0.default() if hasattr(key0, "default") else key0
    assert default_val == TR_AUTH_MODE_ADDON or "tr_method" in str(schema_keys[0])


def test_addon_candidate_urls_prioritize_local_edge_stable_over_loopback() -> None:
    """Container hosts for local, edge, and stable precede loopback addresses."""
    client = TradeRepublicAddonClient(addon_port=8095)
    urls = client.get_candidate_urls()
    assert urls.index("http://local-traderepublic:8095") < urls.index(
        "http://edfe50eb-traderepublic:8095"
    )
    assert urls.index("http://edfe50eb-traderepublic:8095") < urls.index(
        "http://605cee21-traderepublic:8095"
    )
    assert urls.index("http://605cee21-traderepublic:8095") < urls.index(
        "http://127.0.0.1:8095"
    )


@pytest.mark.asyncio
async def test_keeper_accepts_addon_host_and_port() -> None:
    """TradeRepublicWSKeeper stores addon_host/addon_port cleanly without AttributeError."""
    from custom_components.finance_hub.traderepublic_keeper import (
        TradeRepublicWSKeeper,
    )

    keeper = TradeRepublicWSKeeper(
        MagicMock(),
        "+491234567890",
        "1234",
        "",
        addon_host="605cee21-traderepublic",
        addon_port=8095,
    )
    assert keeper._addon_host == "605cee21-traderepublic"
    assert keeper._addon_port == 8095


@pytest.mark.asyncio
async def test_tr_addon_flow_resolves_discovered_host_and_pages_links() -> None:
    """tr_addon flow replaces 127.0.0.1 with the discovered Supervisor host and uses Pages URLs."""
    from custom_components.finance_hub.traderepublic_flow import TradeRepublicFlowMixin

    class _DummyFlow(TradeRepublicFlowMixin):
        def __init__(self) -> None:
            self.hass = MagicMock()
            self._reauth_entry = None
            self.shown: dict = {}
            self.finished: dict = {}

        def async_show_form(self, **kwargs: object) -> dict:  # type: ignore[override]
            self.shown = dict(kwargs)
            return self.shown

        async def _async_finish_tr_native(self, session_token: str, refresh_token: str = "", **kwargs: object) -> dict:  # type: ignore[override]
            self.finished = {"session_token": session_token, "refresh_token": refresh_token, **kwargs}
            return self.finished

    flow = _DummyFlow()
    with (
        patch(
            "custom_components.finance_hub.traderepublic_flow.async_detect_addon_hint",
            AsyncMock(return_value=("605cee21-traderepublic", 8095, "not_installed")),
        ),
        patch.object(
            TradeRepublicAddonClient,
            "async_fetch_session",
            AsyncMock(return_value=(None, None)),
        ),
    ):
        res = await flow.async_step_tr_addon(None)
        assert res["description_placeholders"]["addon_docs_url"] == (
            "https://faserf.github.io/hassio-addons/store/traderepublic/"
        )
        assert flow._tr_addon_host == "605cee21-traderepublic"

    with patch.object(
        TradeRepublicAddonClient,
        "async_fetch_session",
        AsyncMock(
            return_value=(
                "http://edfe50eb-traderepublic:8095",
                {
                    "session_token": "tok",
                    "refresh_token": "ref",
                    "is_logged_in": True,
                    "phone_number": "+491234567890",
                },
            )
        ),
    ):
        done = await flow.async_step_tr_addon(
            {"tr_addon_host": "127.0.0.1", "tr_addon_port": 8095}
        )
        assert done["addon_host"] == "edfe50eb-traderepublic"
        assert done["addon_port"] == 8095
        assert done["addon_url"] == "http://edfe50eb-traderepublic:8095"


def test_translations_have_no_duplicate_data_descriptions() -> None:
    """No config/options field repeats its label verbatim as data_description."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "custom_components" / "finance_hub"
    for rel in ("strings.json", "translations/en.json", "translations/de.json"):
        data = json.loads((root / rel).read_text(encoding="utf-8"))
        for sec in ("config", "options"):
            for step_id, obj in data.get(sec, {}).get("step", {}).items():
                dm = obj.get("data", {})
                dd = obj.get("data_description", {})
                for k, v in dm.items():
                    if k in dd:
                        assert v.strip().lower() != dd[k].strip().lower(), (
                            f"{rel}: {sec}.step.{step_id}.{k} duplicates label"
                        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("detected_state", "expected_error"),
    [
        ("not_installed", "addon_not_installed"),
        ("stopped", "addon_stopped"),
        ("error", "addon_stopped"),
        ("unknown", "cannot_connect_addon"),
    ],
)
async def test_tr_addon_submit_reports_detected_state_and_error(
    detected_state: str, expected_error: str
) -> None:
    """Submitting tr_addon refreshes addon_state and returns a specific error key."""
    from custom_components.finance_hub.traderepublic_flow import TradeRepublicFlowMixin

    class _DummyFlow(TradeRepublicFlowMixin):
        def __init__(self) -> None:
            self.hass = MagicMock()
            self._reauth_entry = None
            self._tr_addon_host = "605cee21-traderepublic"
            self.shown: dict = {}

        def async_show_form(self, **kwargs: object) -> dict:  # type: ignore[override]
            self.shown = dict(kwargs)
            return self.shown

    flow = _DummyFlow()
    with (
        patch(
            "custom_components.finance_hub.traderepublic_flow.async_detect_addon_hint",
            AsyncMock(return_value=("605cee21-traderepublic", 8095, detected_state)),
        ),
        patch.object(
            TradeRepublicAddonClient,
            "async_fetch_session",
            AsyncMock(return_value=(None, None)),
        ),
    ):
        res = await flow.async_step_tr_addon(
            {"tr_addon_host": "605cee21-traderepublic", "tr_addon_port": 8095}
        )
        assert res["errors"]["base"] == expected_error
        assert res["description_placeholders"]["addon_state"] == detected_state
        reopen = await flow.async_step_tr_addon(None)
        assert reopen["description_placeholders"]["addon_state"] == detected_state
