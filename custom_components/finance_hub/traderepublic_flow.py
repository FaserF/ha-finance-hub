"""Native Trade Republic config & reauth flow mixin for ha-fints."""

from __future__ import annotations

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
    CONF_CONNECTION_TYPE,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    CONF_TR_ADDON_HOST,
    CONF_TR_ADDON_PORT,
    CONF_TR_ADDON_URL,
    CONF_TR_AUTH_MODE,
    CONF_TR_DEVICE_ID,
    CONF_TR_INTEREST_RATE,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_TR_ADDON_HOST,
    DEFAULT_TR_ADDON_PORT,
    DEFAULT_TR_INTEREST_RATE,
    DEFAULT_TR_SCAN_INTERVAL,
    DOMAIN,
    TR_AUTH_MODE_ADDON,
    TR_AUTH_MODE_NATIVE,
)
from .traderepublic_addon import TradeRepublicAddonClient
from .traderepublic_api import (
    CannotConnectError,
    InvalidAuthError,
    OTPRequiredError,
    TradeRepublicAPIClient,
)
from .traderepublic_auth import (
    async_web_login_init,
    async_web_login_verify,
    create_tr_http_session,
    generate_device_id,
)

_LOGGER = logging.getLogger(__name__)


class TradeRepublicFlowMixin:
    """Config and reauth flow steps for native Trade Republic API."""

    if TYPE_CHECKING:
        hass: Any
        _reauth_entry: config_entries.ConfigEntry | None
        _tr_phone: str
        _tr_pin: str
        _tr_device_id: str
        _tr_process_id: str | None
        _tr_required_action: str
        _tr_addon_host: str
        _tr_addon_port: int
        _tr_addon_url: str

        def async_show_form(self, **kwargs: Any) -> config_entries.ConfigFlowResult: ...
        def async_create_entry(
            self, **kwargs: Any
        ) -> config_entries.ConfigFlowResult: ...
        def async_abort(self, **kwargs: Any) -> config_entries.ConfigFlowResult: ...
        async def async_set_unique_id(self, unique_id: str | None = None) -> Any: ...
        def _abort_if_unique_id_configured(self, **kwargs: Any) -> None: ...
        async def async_step_eb_credentials(
            self, user_input: dict[str, Any] | None = None
        ) -> config_entries.ConfigFlowResult: ...

    async def async_step_hassio(
        self, discovery_info: Any
    ) -> config_entries.ConfigFlowResult:
        """Handle Supervisor auto-discovery for the Trade Republic companion add-on."""
        cfg = getattr(discovery_info, "config", None) or {}
        if isinstance(cfg, dict):
            self._tr_addon_host = str(cfg.get("host") or DEFAULT_TR_ADDON_HOST)
            self._tr_addon_port = int(cfg.get("port") or DEFAULT_TR_ADDON_PORT)
        _LOGGER.info("Supervisor auto-discovered Trade Republic companion add-on")
        return await self.async_step_tr_addon()

    async def async_step_tr_hint(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Let the user choose Companion Add-on (Default) or fallbacks with pros/cons."""
        if user_input is not None:
            mode = str(user_input.get("tr_method", TR_AUTH_MODE_ADDON))
            if mode == "psd2":
                return await self.async_step_eb_credentials()
            if mode == TR_AUTH_MODE_NATIVE:
                return await self.async_step_tr_native()
            return await self.async_step_tr_addon()

        return self.async_show_form(
            step_id="tr_hint",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "tr_method", default=TR_AUTH_MODE_ADDON
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value=TR_AUTH_MODE_ADDON,
                                    label="Companion Add-on (Recommended — 24/7 Keeper, QR Login, survives restarts, handles AWS WAF)",
                                ),
                                SelectOptionDict(
                                    value=TR_AUTH_MODE_NATIVE,
                                    label="Direct REST / App-Push or Cookie (Fallback — no add-on, but may hit HTTP 401)",
                                ),
                                SelectOptionDict(
                                    value="psd2",
                                    label="Trade Republic PSD2 via Enable Banking (Cash-only, no depot/positions)",
                                ),
                            ],
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            description_placeholders={
                "compare_url": "https://github.com/FaserF/ha-finance-hub"
            },
        )

    async def async_step_tr_addon(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Auto-detect or manually connect to the Trade Republic Session Keeper add-on."""
        errors: dict[str, str] = {}
        host = str(
            (user_input or {}).get(CONF_TR_ADDON_HOST)
            or getattr(self, "_tr_addon_host", DEFAULT_TR_ADDON_HOST)
        ).strip()
        port = int(
            (user_input or {}).get(CONF_TR_ADDON_PORT)
            or getattr(self, "_tr_addon_port", DEFAULT_TR_ADDON_PORT)
        )
        self._tr_addon_host = host
        self._tr_addon_port = port

        async with TradeRepublicAddonClient(
            addon_host=host, addon_port=port
        ) as addon_client:
            found_url, data = await addon_client.async_fetch_session(
                preferred_host=host, preferred_port=port
            )

        if found_url:
            self._tr_addon_url = found_url
            if data and data.get("session_token") and data.get("is_logged_in", True):
                self._tr_phone = str(
                    data.get("phone_number")
                    or getattr(self, "_tr_phone", "")
                    or "addon"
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
            return await self.async_step_tr_addon_scan()

        if user_input is not None:
            errors["base"] = "cannot_connect_addon"

        return self.async_show_form(
            step_id="tr_addon",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TR_ADDON_HOST, default=host): str,
                    vol.Required(CONF_TR_ADDON_PORT, default=port): int,
                }
            ),
            errors=errors,
            description_placeholders={
                "addon_url": "https://my.home-assistant.io/redirect/supervisor_addon/?addon=605cee21_traderepublic&repository_url=https://github.com/FaserF/hassio-addons",
                "addon_docs_url": "https://github.com/FaserF/hassio-addons/blob/master/traderepublic/DOCS.md",
                "addon_repo_url": "https://github.com/FaserF/hassio-addons/tree/master/traderepublic",
            },
        )

    async def async_step_tr_addon_scan(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Complete Trade Republic login via the companion add-on (QR or Ingress UI)."""
        errors: dict[str, str] = {}
        host = str(getattr(self, "_tr_addon_host", DEFAULT_TR_ADDON_HOST))
        port = int(getattr(self, "_tr_addon_port", DEFAULT_TR_ADDON_PORT))
        url = str(getattr(self, "_tr_addon_url", "") or f"http://{host}:{port}")

        if user_input is not None:
            async with TradeRepublicAddonClient(
                addon_url=url, addon_host=host, addon_port=port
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
                self._tr_phone = str(
                    data.get("phone_number")
                    or getattr(self, "_tr_phone", "")
                    or "addon"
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
            errors["base"] = "approval_pending"

        return self.async_show_form(
            step_id="tr_addon_scan",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={"addon_url": url},
        )

    async def async_step_reauth_confirm_tr_native(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle reauthentication for native Trade Republic entries."""
        if self._reauth_entry is not None and not getattr(self, "_tr_phone", ""):
            self._tr_phone = str(self._reauth_entry.data.get(CONF_TR_PHONE_NUMBER, ""))
        if user_input is None:
            return await self.async_step_tr_hint()
        return await self.async_step_tr_native(user_input)

    def _get_or_create_tr_device_id(self) -> str:
        """Return existing device_id from reauth entry or generate a persistent one."""
        dev_id = getattr(self, "_tr_device_id", "")
        if not dev_id and self._reauth_entry is not None:
            dev_id = str(self._reauth_entry.data.get(CONF_TR_DEVICE_ID) or "")
        if not dev_id:
            dev_id = generate_device_id()
        self._tr_device_id = dev_id
        return dev_id

    async def _async_finish_tr_native(
        self,
        session_token: str,
        refresh_token: str = "",
        *,
        auth_mode: str = TR_AUTH_MODE_NATIVE,
        addon_url: str = "",
        addon_host: str = DEFAULT_TR_ADDON_HOST,
        addon_port: int = DEFAULT_TR_ADDON_PORT,
    ) -> config_entries.ConfigFlowResult:
        """Persist Trade Republic credentials (add-on default or native fallback) for setup or reauth."""
        device_id = self._get_or_create_tr_device_id()
        extra_addon: dict[str, Any] = {CONF_TR_AUTH_MODE: auth_mode}
        if addon_url:
            extra_addon[CONF_TR_ADDON_URL] = addon_url
        if auth_mode == TR_AUTH_MODE_ADDON:
            extra_addon[CONF_TR_ADDON_HOST] = addon_host
            extra_addon[CONF_TR_ADDON_PORT] = addon_port
        if self._reauth_entry is not None:
            new_data = {
                **self._reauth_entry.data,
                CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE,
                CONF_TR_PHONE_NUMBER: self._tr_phone,
                CONF_TR_SESSION_TOKEN: session_token,
                CONF_TR_DEVICE_ID: device_id,
                **extra_addon,
            }
            if self._tr_pin:
                new_data[CONF_PIN] = self._tr_pin
            if refresh_token:
                new_data[CONF_TR_REFRESH_TOKEN] = refresh_token
            self.hass.data.setdefault(DOMAIN, {}).setdefault(
                "_ignore_next_reload", set()
            ).add(self._reauth_entry.entry_id)
            self.hass.config_entries.async_update_entry(
                self._reauth_entry, data=new_data
            )
            keeper = self.hass.data.get(DOMAIN, {}).get(
                f"{self._reauth_entry.entry_id}_tr_keeper"
            )
            if keeper is not None:
                keeper.clear_auth_rejected()
                keeper.update_tokens(
                    session_token, refresh_token or None, device_id=device_id
                )
                await keeper.async_save_tokens()
            else:
                from .mariadb_kv import HubStore

                tok_store = HubStore(
                    self.hass, 1, f"{DOMAIN}_tr_tokens_{self._reauth_entry.entry_id}"
                )
                await tok_store.async_save(
                    {
                        CONF_TR_SESSION_TOKEN: session_token,
                        CONF_TR_REFRESH_TOKEN: refresh_token,
                        CONF_TR_DEVICE_ID: device_id,
                    }
                )
            from .config_flow_fints import clear_auth_repair_issues

            clear_auth_repair_issues(self.hass, self._reauth_entry.entry_id)
            await self.hass.config_entries.async_reload(self._reauth_entry.entry_id)
            return self.async_abort(reason="reauth_successful")

        await self.async_set_unique_id(f"tr_{self._tr_phone}")
        self._abort_if_unique_id_configured()
        data_out: dict[str, Any] = {
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE,
            CONF_TR_PHONE_NUMBER: self._tr_phone,
            CONF_PIN: self._tr_pin,
            CONF_TR_SESSION_TOKEN: session_token,
            CONF_TR_DEVICE_ID: device_id,
            CONF_SCAN_INTERVAL: DEFAULT_TR_SCAN_INTERVAL,
            CONF_TR_INTEREST_RATE: DEFAULT_TR_INTEREST_RATE,
            **extra_addon,
        }
        if refresh_token:
            data_out[CONF_TR_REFRESH_TOKEN] = refresh_token
        return self.async_create_entry(
            title="Trade Republic",
            data=data_out,
        )

    async def async_step_tr_native(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Configure or reauth Trade Republic via native v2 App Push / 2FA or cookie."""
        errors: dict[str, str] = {}

        if user_input is not None:
            phone = str(user_input.get(CONF_TR_PHONE_NUMBER) or "").strip()
            pin = str(user_input.get(CONF_PIN) or "").strip()
            sess_tok = (
                str(user_input.get(CONF_TR_SESSION_TOKEN) or "")
                .strip()
                .strip('"')
                .strip("'")
            )
            ref_tok = (
                str(user_input.get(CONF_TR_REFRESH_TOKEN) or "")
                .strip()
                .strip('"')
                .strip("'")
            )

            if not phone:
                errors[CONF_TR_PHONE_NUMBER] = "invalid_auth"
            if pin and (not pin.isdigit() or not (4 <= len(pin) <= 6)):
                errors[CONF_PIN] = "invalid_pin"

            if not errors:
                self._tr_phone = phone
                self._tr_pin = pin
                if sess_tok:
                    client = TradeRepublicAPIClient(
                        phone,
                        pin,
                        session_token=sess_tok,
                        device_id=self._get_or_create_tr_device_id(),
                    )
                    try:
                        await client.connect()
                        if await client.verify_session():
                            return await self._async_finish_tr_native(sess_tok, ref_tok)
                        errors["base"] = "invalid_auth"
                    except CannotConnectError:
                        errors["base"] = "cannot_connect"
                    except InvalidAuthError:
                        errors["base"] = "invalid_auth"
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.error("TR cookie verification error: %s", err)
                        errors["base"] = "unknown"
                    finally:
                        await client.close()
                elif pin:
                    try:
                        async with create_tr_http_session() as tr_session:
                            res = await async_web_login_init(
                                tr_session,
                                phone,
                                pin,
                                device_id=self._get_or_create_tr_device_id(),
                            )
                        self._tr_process_id = str(res["processId"])
                        self._tr_required_action = str(
                            res.get("requiredAction") or "DEVICE_CONFIRMATION"
                        )
                        if self._tr_required_action == "AUTHENTICATOR_VERIFICATION":
                            return await self.async_step_tr_mfa()
                        return await self.async_step_tr_mfa_push()
                    except InvalidAuthError:
                        errors["base"] = "invalid_auth"
                    except CannotConnectError as err:
                        _LOGGER.warning("TR native login init failed: %s", err)
                        errors["base"] = "cannot_connect"
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.error("Unexpected TR native login error: %s", err)
                        errors["base"] = "unknown"
                else:
                    errors["base"] = "invalid_auth"

        step_id = (
            "reauth_confirm_tr_native"
            if self._reauth_entry is not None
            else "tr_native"
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_TR_PHONE_NUMBER,
                        default=getattr(self, "_tr_phone", "") or "",
                    ): str,
                    vol.Optional(CONF_PIN): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Optional(CONF_TR_SESSION_TOKEN): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Optional(CONF_TR_REFRESH_TOKEN): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_tr_mfa_push(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle Trade Republic app push confirmation (with optional code fallback)."""
        return await self.async_step_tr_mfa(user_input)

    async def async_step_tr_mfa(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Complete Trade Republic v2 REST 2FA / push verification."""
        errors: dict[str, str] = {}
        if user_input is not None and self._tr_process_id:
            code = str(user_input.get("code") or "").strip()
            try:
                async with create_tr_http_session() as tr_session:
                    tokens = await async_web_login_verify(
                        tr_session,
                        self._tr_process_id,
                        code,
                        device_id=self._get_or_create_tr_device_id(),
                    )
                self._tr_process_id = None
                return await self._async_finish_tr_native(
                    tokens["session_token"],
                    tokens.get("refresh_token", ""),
                )
            except OTPRequiredError:
                errors["base"] = "approval_pending"
            except InvalidAuthError:
                errors["base"] = "invalid_code"
            except CannotConnectError:
                errors["base"] = "cannot_connect"
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Unexpected TR MFA verification error: %s", err)
                errors["base"] = "unknown"

        step = (
            "tr_mfa_push"
            if self._tr_required_action != "AUTHENTICATOR_VERIFICATION"
            else "tr_mfa"
        )
        return self.async_show_form(
            step_id=step,
            data_schema=vol.Schema({vol.Optional("code", default=""): str}),
            errors=errors,
        )
