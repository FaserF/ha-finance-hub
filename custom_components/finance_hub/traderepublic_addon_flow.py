"""Trade Republic companion add-on login, QR, 2FA, Ingress & status-aware reauth steps."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_PIN,
    CONF_TR_PHONE_NUMBER,
    DEFAULT_TR_ADDON_HOST,
    DEFAULT_TR_ADDON_PORT,
    TR_AUTH_MODE_ADDON,
)
from .traderepublic_addon import (
    TradeRepublicAddonClient,
    _extract_host_port,
    async_detect_addon_hint,
)
from .traderepublic_flow_helpers import (
    TR_QR_LOADING_SVG,
    map_tr_addon_login_error,
    normalize_tr_phone,
    resolve_tr_addon_ingress_url,
    seed_tr_reauth_attrs,
)

_LOGGER = logging.getLogger(__name__)


class TradeRepublicAddonFlowMixin:
    """Interactive add-on auth steps (Phone+PIN -> 2FA, QR, Ingress, status-aware reauth)."""

    if TYPE_CHECKING:
        hass: Any
        _reauth_entry: config_entries.ConfigEntry | None
        _tr_phone: str
        _tr_pin: str
        _tr_addon_host: str
        _tr_addon_port: int
        _tr_addon_url: str
        _tr_addon_2fa_timed_out: bool

        def async_show_form(self, **kwargs: Any) -> config_entries.ConfigFlowResult: ...
        async def async_step_tr_addon(
            self, user_input: dict[str, Any] | None = None
        ) -> config_entries.ConfigFlowResult: ...
        async def async_step_tr_native(
            self, user_input: dict[str, Any] | None = None
        ) -> config_entries.ConfigFlowResult: ...
        async def _async_finish_tr_native(
            self,
            session_token: str,
            refresh_token: str = "",
            *,
            auth_mode: str = ...,
            addon_url: str = "",
            addon_host: str = ...,
            addon_port: int = ...,
        ) -> config_entries.ConfigFlowResult: ...

    def _addon_conn(self) -> tuple[str, int, str, str]:
        host = str(getattr(self, "_tr_addon_host", DEFAULT_TR_ADDON_HOST))
        port = int(getattr(self, "_tr_addon_port", DEFAULT_TR_ADDON_PORT))
        url = str(getattr(self, "_tr_addon_url", "") or f"http://{host}:{port}")
        ingress_url = resolve_tr_addon_ingress_url(host, url)
        return host, port, url, ingress_url

    async def _async_finish_from_addon_session(
        self, found_url: str, data: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        host, port, _, _ = self._addon_conn()
        found_host, found_port = _extract_host_port(found_url)
        host = found_host or host
        port = found_port or port
        self._tr_addon_host = host
        self._tr_addon_port = port
        self._tr_addon_url = found_url
        self._tr_phone = str(
            data.get("phone_number") or getattr(self, "_tr_phone", "") or "addon"
        )
        self._tr_pin = ""
        return await self._async_finish_tr_native(
            str(data["session_token"]),
            str(data.get("refresh_token") or ""),
            auth_mode=TR_AUTH_MODE_ADDON,
            addon_url=found_url,
            addon_host=host,
            addon_port=port,
        )

    async def async_step_tr_addon_scan(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Unified add-on login: Phone+PIN (App Push) or leave PIN empty for inline QR."""
        errors: dict[str, str] = {}
        host, port, url, ingress_url = self._addon_conn()

        if user_input is not None:
            raw_phone = str(user_input.get(CONF_TR_PHONE_NUMBER) or "")
            raw_pin = str(user_input.get(CONF_PIN) or "").strip()

            if raw_pin:
                phone, phone_ok = normalize_tr_phone(raw_phone)
                if not phone_ok:
                    errors[CONF_TR_PHONE_NUMBER] = "invalid_phone"
                if not raw_pin.isdigit() or not (4 <= len(raw_pin) <= 6):
                    errors[CONF_PIN] = "invalid_pin"
                if not errors:
                    self._tr_phone = phone
                    self._tr_pin = raw_pin
                    async with TradeRepublicAddonClient(
                        hass=self.hass, addon_url=url, addon_host=host, addon_port=port
                    ) as addon_client:
                        status, body = await addon_client.async_init_login_status(
                            url, phone, raw_pin
                        )
                    if status == 200 and isinstance(body, dict) and body.get("success"):
                        self._tr_addon_2fa_timed_out = False
                        return await self.async_step_tr_addon_2fa()
                    errors["base"] = map_tr_addon_login_error(status, body)
            else:
                if raw_phone.strip():
                    phone, _ = normalize_tr_phone(raw_phone)
                    if phone:
                        self._tr_phone = phone
                async with TradeRepublicAddonClient(
                    hass=self.hass, addon_url=url, addon_host=host, addon_port=port
                ) as addon_client:
                    found_url, data = await addon_client.async_fetch_session(
                        preferred_url=url
                    )
                if (
                    found_url
                    and data
                    and data.get("session_token")
                    and data.get("is_logged_in", True)
                ):
                    return await self._async_finish_from_addon_session(found_url, data)
                return await self.async_step_tr_addon_qr()

        phone_default = getattr(self, "_tr_phone", "") or ""
        phone_key = (
            vol.Optional(CONF_TR_PHONE_NUMBER, default=phone_default)
            if phone_default and phone_default != "addon"
            else vol.Optional(CONF_TR_PHONE_NUMBER)
        )
        return self.async_show_form(
            step_id="tr_addon_scan",
            data_schema=vol.Schema(
                {
                    phone_key: str,
                    vol.Optional(CONF_PIN): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
            description_placeholders={"addon_url": url, "ingress_url": ingress_url},
        )

    async def async_step_tr_addon_qr(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Display inline QR code from the companion add-on for camera login."""
        errors: dict[str, str] = {}
        host, port, url, ingress_url = self._addon_conn()
        qr_image: str | None = None

        async with TradeRepublicAddonClient(
            hass=self.hass, addon_url=url, addon_host=host, addon_port=port
        ) as addon_client:
            if user_input is not None:
                found_url, data = await addon_client.async_fetch_session(
                    preferred_url=url
                )
                if (
                    found_url
                    and data
                    and data.get("session_token")
                    and data.get("is_logged_in", True)
                ):
                    return await self._async_finish_from_addon_session(found_url, data)
                errors["base"] = "qr_not_confirmed"

            for attempt in range(3):
                found_url, payload = await addon_client.async_fetch_qr(
                    force_refresh=(attempt == 1), preferred_url=url
                )
                if found_url:
                    url = found_url
                    self._tr_addon_url = found_url
                    found_host, found_port = _extract_host_port(found_url)
                    if found_host:
                        host = found_host
                        self._tr_addon_host = found_host
                    if found_port:
                        port = found_port
                        self._tr_addon_port = found_port
                    ingress_url = resolve_tr_addon_ingress_url(host, url)
                if isinstance(payload, dict) and payload.get("is_logged_in"):
                    sess_url, sess_data = await addon_client.async_fetch_session(
                        preferred_url=url
                    )
                    if sess_url and sess_data and sess_data.get("session_token"):
                        return await self._async_finish_from_addon_session(
                            sess_url, sess_data
                        )
                if isinstance(payload, dict) and payload.get("qr_code"):
                    qr_image = str(payload["qr_code"])
                    break
                if attempt < 2:
                    await asyncio.sleep(1)

        return self.async_show_form(
            step_id="tr_addon_qr",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={
                "qr_image": qr_image or TR_QR_LOADING_SVG,
                "addon_url": url,
                "ingress_url": ingress_url,
            },
        )

    async def async_step_tr_addon_2fa(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Wait for Trade Republic App Push confirmation (or optional 4-digit code)."""
        errors: dict[str, str] = {}
        host, port, url, ingress_url = self._addon_conn()

        if user_input is not None:
            if getattr(self, "_tr_addon_2fa_timed_out", False):
                self._tr_addon_2fa_timed_out = False
                phone = getattr(self, "_tr_phone", "")
                pin = getattr(self, "_tr_pin", "")
                if phone and pin:
                    async with TradeRepublicAddonClient(
                        hass=self.hass, addon_url=url, addon_host=host, addon_port=port
                    ) as addon_client:
                        status, body = await addon_client.async_init_login_status(
                            url, phone, pin
                        )
                    if status == 200 and isinstance(body, dict) and body.get("success"):
                        return self.async_show_form(
                            step_id="tr_addon_2fa",
                            data_schema=vol.Schema({vol.Optional("code", default=""): str}),
                            errors={},
                            description_placeholders={
                                "addon_url": url,
                                "ingress_url": ingress_url,
                            },
                        )
                    errors["base"] = map_tr_addon_login_error(status, body)
                    return self.async_show_form(
                        step_id="tr_addon_2fa",
                        data_schema=vol.Schema({vol.Optional("code", default=""): str}),
                        errors=errors,
                        description_placeholders={
                            "addon_url": url,
                            "ingress_url": ingress_url,
                        },
                    )
                return await self.async_step_tr_addon_scan()

            code = str(user_input.get("code") or "").strip()
            async with TradeRepublicAddonClient(
                hass=self.hass, addon_url=url, addon_host=host, addon_port=port
            ) as addon_client:
                for attempt in range(4):
                    status, body = await addon_client.async_verify_2fa_status(url, code)
                    if (
                        status == 200
                        and isinstance(body, dict)
                        and body.get("session_token")
                    ):
                        return await self._async_finish_from_addon_session(url, body)
                    if status in (405, 422, 426):
                        errors["base"] = map_tr_addon_login_error(status, body)
                        break
                    if isinstance(body, dict):
                        err_text = f"{body.get('error', '')} {body.get('detail', '')}".lower()
                        if any(t in err_text for t in ("timeout", "expired", "2 minutes")):
                            self._tr_addon_2fa_timed_out = True
                            errors["base"] = "timeout_expired"
                            break
                        if any(t in err_text for t in ("missing", "header", "waf")):
                            errors["base"] = "addon_api_error"
                            break
                    sess_url, sess_data = await addon_client.async_fetch_session(
                        preferred_url=url
                    )
                    if (
                        sess_url
                        and sess_data
                        and sess_data.get("session_token")
                        and sess_data.get("is_logged_in", True)
                    ):
                        return await self._async_finish_from_addon_session(
                            sess_url, sess_data
                        )
                    if attempt < 3:
                        await asyncio.sleep(1.5)

            if not errors:
                errors["base"] = "approval_pending"

        return self.async_show_form(
            step_id="tr_addon_2fa",
            data_schema=vol.Schema({vol.Optional("code", default=""): str}),
            errors=errors,
            description_placeholders={"addon_url": url, "ingress_url": ingress_url},
        )

    async def async_step_tr_addon_ingress(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Open the add-on Ingress Web UI and sync the session on Submit."""
        errors: dict[str, str] = {}
        host, port, url, ingress_url = self._addon_conn()

        if user_input is not None:
            async with TradeRepublicAddonClient(
                hass=self.hass, addon_url=url, addon_host=host, addon_port=port
            ) as addon_client:
                found_url, data = await addon_client.async_fetch_session(
                    preferred_url=url
                )
            if (
                found_url
                and data
                and data.get("session_token")
                and data.get("is_logged_in", True)
            ):
                return await self._async_finish_from_addon_session(found_url, data)
            errors["base"] = "approval_pending"

        return self.async_show_form(
            step_id="tr_addon_ingress",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={"addon_url": url, "ingress_url": ingress_url},
        )

    async def async_step_reauth_confirm_tr_native(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Status-aware reauthentication entry point for Trade Republic entries."""
        seed_tr_reauth_attrs(self, self._reauth_entry)
        if user_input is not None:
            return await self.async_step_tr_native(user_input)
        return await self.async_step_tr_reauth_addon()

    async def async_step_tr_reauth_addon(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Show status-aware reauth options based on live companion add-on state."""
        seed_tr_reauth_attrs(self, self._reauth_entry)
        errors: dict[str, str] = {}
        hint_host, hint_port, addon_state = await async_detect_addon_hint(self.hass)
        host = str(getattr(self, "_tr_addon_host", "") or hint_host)
        port = int(getattr(self, "_tr_addon_port", 0) or hint_port)
        url = str(getattr(self, "_tr_addon_url", "") or f"http://{host}:{port}")

        async with TradeRepublicAddonClient(
            hass=self.hass, addon_url=url, addon_host=host, addon_port=port
        ) as addon_client:
            found_url, sess_data = await addon_client.async_fetch_session(
                preferred_url=url, preferred_host=host, preferred_port=port
            )

        if found_url:
            found_host, found_port = _extract_host_port(found_url)
            host = found_host or host
            port = found_port or port
            url = found_url
            self._tr_addon_host = host
            self._tr_addon_port = port
            self._tr_addon_url = found_url
        has_session = bool(
            found_url
            and sess_data
            and sess_data.get("session_token")
            and sess_data.get("is_logged_in", True)
        )

        if user_input is not None:
            action = str(user_input.get("reauth_action") or "")
            if action == "addon_sync" and found_url and sess_data and has_session:
                return await self._async_finish_from_addon_session(found_url, sess_data)
            if action == "addon_login":
                return await self.async_step_tr_addon_scan()
            if action == "addon_qr":
                return await self.async_step_tr_addon_qr()
            if action == "addon_ingress":
                return await self.async_step_tr_addon_ingress()
            if action == "addon_setup":
                return await self.async_step_tr_addon()
            if action == "native":
                return await self.async_step_tr_native()
            errors["base"] = "cannot_connect_addon"

        if found_url and has_session:
            status_text = f"Companion add-on detected at `{url}` with an **active session**."
            default_action = "addon_sync"
            options = [
                SelectOptionDict(
                    value="addon_sync", label="Sync active session from add-on (1 click)"
                ),
                SelectOptionDict(value="addon_qr", label="New QR code login via add-on"),
                SelectOptionDict(
                    value="addon_login", label="Phone & PIN login via add-on"
                ),
                SelectOptionDict(
                    value="native", label="Direct REST / App Push or manual cookie"
                ),
            ]
        elif found_url:
            status_text = f"Companion add-on is running at `{url}`, but **not signed in yet**."
            default_action = "addon_login"
            options = [
                SelectOptionDict(
                    value="addon_login",
                    label="Phone & PIN login via add-on (Recommended — App Push)",
                ),
                SelectOptionDict(value="addon_qr", label="Inline QR code login via add-on"),
                SelectOptionDict(value="addon_ingress", label="Open Add-on Web UI (Ingress)"),
                SelectOptionDict(
                    value="native", label="Direct REST / App Push or manual cookie"
                ),
            ]
        else:
            status_text = (
                f"Companion add-on unreachable (`{url}`, state: `{addon_state}`). "
                "Use direct login or reconnect the add-on."
            )
            default_action = "native"
            options = [
                SelectOptionDict(
                    value="native", label="Direct REST / App Push or manual cookie"
                ),
                SelectOptionDict(value="addon_setup", label="Configure / reconnect add-on"),
            ]

        return self.async_show_form(
            step_id="tr_reauth_addon",
            data_schema=vol.Schema(
                {
                    vol.Required("reauth_action", default=default_action): SelectSelector(
                        SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                    )
                }
            ),
            errors=errors,
            description_placeholders={
                "addon_status": status_text,
                "addon_url": url,
                "ingress_url": resolve_tr_addon_ingress_url(host, url),
            },
        )
