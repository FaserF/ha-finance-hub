"""Tests for Trade Republic add-on login, QR, 2FA, Ingress, and status-aware reauth."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.traderepublic_addon import TradeRepublicAddonClient
from custom_components.finance_hub.traderepublic_flow import TradeRepublicFlowMixin
from custom_components.finance_hub.traderepublic_flow_helpers import (
    map_tr_addon_login_error,
    normalize_tr_phone,
    resolve_tr_addon_ingress_url,
)


class _DummyFlow(TradeRepublicFlowMixin):
    def __init__(self, reauth_entry: object | None = None) -> None:
        self.hass = MagicMock()
        self._reauth_entry = reauth_entry  # type: ignore[assignment]
        self._tr_addon_host = "605cee21-traderepublic"
        self._tr_addon_port = 8095
        self._tr_addon_url = "http://605cee21-traderepublic:8095"
        self.shown: dict = {}
        self.finished: dict = {}
        self.native_called = False
        self.addon_setup_called = False

    def async_show_form(self, **kwargs: object) -> dict:  # type: ignore[override]
        self.shown = dict(kwargs)
        return self.shown

    async def _async_finish_tr_native(  # type: ignore[override]
        self, session_token: str, refresh_token: str = "", **kwargs: object
    ) -> dict:
        self.finished = {
            "session_token": session_token,
            "refresh_token": refresh_token,
            **kwargs,
        }
        return self.finished

    async def async_step_tr_native(self, user_input: dict | None = None) -> dict:  # type: ignore[override]
        self.native_called = True
        return {"step_id": "tr_native"}

    async def async_step_tr_addon(self, user_input: dict | None = None) -> dict:  # type: ignore[override]
        self.addon_setup_called = True
        return {"step_id": "tr_addon"}


def test_normalize_tr_phone_and_ingress_url() -> None:
    assert normalize_tr_phone("0170 123-4567") == ("+491701234567", True)
    assert normalize_tr_phone("0049 170 1234567") == ("+491701234567", True)
    assert normalize_tr_phone("+436601234567") == ("+436601234567", True)
    assert normalize_tr_phone("123")[1] is False

    assert (
        resolve_tr_addon_ingress_url(
            "605cee21-traderepublic", "http://605cee21-traderepublic:8095"
        )
        == "/hassio/ingress/605cee21_traderepublic"
    )
    assert (
        resolve_tr_addon_ingress_url("127.0.0.1", "http://127.0.0.1:8095")
        == "http://127.0.0.1:8095"
    )

    assert map_tr_addon_login_error(0, None) == "cannot_connect_addon"
    assert map_tr_addon_login_error(426, None) == "addon_api_outdated"
    assert map_tr_addon_login_error(405, None) == "addon_api_error"
    assert map_tr_addon_login_error(400, {"detail": "bad pin"}) == "invalid_auth"
    assert (
        map_tr_addon_login_error(400, {"detail": "MISSING_REQUIRED_HEADER"})
        == "addon_api_error"
    )


@pytest.mark.asyncio
async def test_addon_scan_phone_pin_to_2fa_and_finish() -> None:
    flow = _DummyFlow()
    with (
        patch.object(
            TradeRepublicAddonClient,
            "async_init_login_status",
            AsyncMock(return_value=(200, {"success": True})),
        ) as mock_init,
        patch.object(
            TradeRepublicAddonClient,
            "async_verify_2fa_status",
            AsyncMock(
                return_value=(
                    200,
                    {
                        "session_token": "jwt-sess",
                        "refresh_token": "jwt-ref",
                        "phone_number": "+491701234567",
                    },
                )
            ),
        ),
    ):
        form = await flow.async_step_tr_addon_scan(
            {"phone_number": "0170 1234567", "pin": "1234"}
        )
        assert form["step_id"] == "tr_addon_2fa"
        mock_init.assert_awaited_once_with(
            "http://605cee21-traderepublic:8095", "+491701234567", "1234"
        )
        done: dict[str, Any] = dict(await flow.async_step_tr_addon_2fa({"code": ""}))
        assert done["session_token"] == "jwt-sess"
        assert done["auth_mode"] == "addon"


@pytest.mark.asyncio
async def test_addon_scan_empty_pin_opens_inline_qr_and_finishes() -> None:
    flow = _DummyFlow()
    qr_uri = "data:image/png;base64,AAAA"
    with (
        patch.object(
            TradeRepublicAddonClient,
            "async_fetch_session",
            AsyncMock(return_value=(None, None)),
        ),
        patch.object(
            TradeRepublicAddonClient,
            "async_fetch_qr",
            AsyncMock(
                return_value=(
                    "http://605cee21-traderepublic:8095",
                    {"qr_code": qr_uri, "is_logged_in": False},
                )
            ),
        ),
    ):
        qr_form = await flow.async_step_tr_addon_scan({"phone_number": "", "pin": ""})
        assert qr_form["step_id"] == "tr_addon_qr"
        placeholders = qr_form["description_placeholders"]
        assert placeholders is not None
        assert placeholders["qr_image"] == qr_uri
        assert placeholders["ingress_url"] == "/hassio/ingress/605cee21_traderepublic"

    with patch.object(
        TradeRepublicAddonClient,
        "async_fetch_session",
        AsyncMock(
            return_value=(
                "http://605cee21-traderepublic:8095",
                {
                    "session_token": "qr-tok",
                    "refresh_token": "qr-ref",
                    "is_logged_in": True,
                    "phone_number": "+491709998888",
                },
            )
        ),
    ):
        done: dict[str, Any] = dict(await flow.async_step_tr_addon_qr({}))
        assert done["session_token"] == "qr-tok"
        assert done["auth_mode"] == "addon"


@pytest.mark.asyncio
async def test_addon_2fa_timeout_reinit_and_session_fallback() -> None:
    flow = _DummyFlow()
    flow._tr_phone = "+491701234567"
    flow._tr_pin = "1234"
    with (
        patch.object(
            TradeRepublicAddonClient,
            "async_verify_2fa_status",
            AsyncMock(return_value=(200, {"error": "Timeout after 2 minutes"})),
        ),
        patch.object(
            TradeRepublicAddonClient,
            "async_init_login_status",
            AsyncMock(return_value=(200, {"success": True})),
        ) as mock_reinit,
    ):
        res = await flow.async_step_tr_addon_2fa({"code": ""})
        assert res["errors"] is not None
        assert res["errors"]["base"] == "timeout_expired"
        assert flow._tr_addon_2fa_timed_out is True

        res2 = await flow.async_step_tr_addon_2fa({"code": ""})
        assert res2["step_id"] == "tr_addon_2fa"
        assert res2["errors"] == {}
        mock_reinit.assert_awaited_once()

    with (
        patch.object(
            TradeRepublicAddonClient,
            "async_verify_2fa_status",
            AsyncMock(return_value=(200, {"success": False})),
        ),
        patch.object(
            TradeRepublicAddonClient,
            "async_fetch_session",
            AsyncMock(
                return_value=(
                    "http://605cee21-traderepublic:8095",
                    {"session_token": "fallback-tok", "is_logged_in": True},
                )
            ),
        ),
    ):
        done: dict[str, Any] = dict(await flow.async_step_tr_addon_2fa({"code": ""}))
        assert done["session_token"] == "fallback-tok"


@pytest.mark.asyncio
async def test_status_aware_reauth_addon_modes() -> None:
    entry = MagicMock()
    entry.data = {"phone_number": "+491701112222"}
    entry.options = {}

    flow = _DummyFlow(reauth_entry=entry)
    with (
        patch(
            "custom_components.finance_hub.traderepublic_addon_flow.async_detect_addon_hint",
            AsyncMock(return_value=("605cee21-traderepublic", 8095, "started")),
        ),
        patch.object(
            TradeRepublicAddonClient,
            "async_fetch_session",
            AsyncMock(
                return_value=(
                    "http://605cee21-traderepublic:8095",
                    {
                        "session_token": "live-tok",
                        "refresh_token": "live-ref",
                        "is_logged_in": True,
                    },
                )
            ),
        ),
    ):
        form = await flow.async_step_reauth_confirm_tr_native(None)
        assert form["step_id"] == "tr_reauth_addon"
        done: dict[str, Any] = dict(
            await flow.async_step_tr_reauth_addon({"reauth_action": "addon_sync"})
        )
        assert done["session_token"] == "live-tok"
        assert done["auth_mode"] == "addon"

    flow2 = _DummyFlow(reauth_entry=entry)
    with (
        patch(
            "custom_components.finance_hub.traderepublic_addon_flow.async_detect_addon_hint",
            AsyncMock(return_value=("605cee21-traderepublic", 8095, "started")),
        ),
        patch.object(
            TradeRepublicAddonClient,
            "async_fetch_session",
            AsyncMock(
                return_value=(
                    "http://605cee21-traderepublic:8095",
                    {"is_logged_in": False},
                )
            ),
        ),
        patch(
            "custom_components.finance_hub.traderepublic_addon_flow.SelectOptionDict",
            side_effect=lambda **kw: kw,
        ),
        patch(
            "custom_components.finance_hub.traderepublic_addon_flow.SelectSelectorConfig",
            side_effect=lambda **kw: kw,
        ) as cfg_mock2,
    ):
        form2 = await flow2.async_step_tr_reauth_addon(None)
        opts = [o["value"] for o in cfg_mock2.call_args.kwargs["options"]]
        assert form2["step_id"] == "tr_reauth_addon"
        assert "addon_login" in opts and "addon_qr" in opts and "addon_ingress" in opts

    flow3 = _DummyFlow(reauth_entry=entry)
    with (
        patch(
            "custom_components.finance_hub.traderepublic_addon_flow.async_detect_addon_hint",
            AsyncMock(return_value=("605cee21-traderepublic", 8095, "stopped")),
        ),
        patch.object(
            TradeRepublicAddonClient,
            "async_fetch_session",
            AsyncMock(return_value=(None, None)),
        ),
        patch(
            "custom_components.finance_hub.traderepublic_addon_flow.SelectOptionDict",
            side_effect=lambda **kw: kw,
        ),
        patch(
            "custom_components.finance_hub.traderepublic_addon_flow.SelectSelectorConfig",
            side_effect=lambda **kw: kw,
        ) as cfg_mock3,
    ):
        form3 = await flow3.async_step_tr_reauth_addon(None)
        opts3 = [o["value"] for o in cfg_mock3.call_args.kwargs["options"]]
        assert form3["step_id"] == "tr_reauth_addon"
        assert opts3 == ["native", "addon_setup"]
        await flow3.async_step_tr_reauth_addon({"reauth_action": "native"})
        assert flow3.native_called is True
