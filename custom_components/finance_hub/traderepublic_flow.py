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
    CONF_TR_DEVICE_ID,
    CONF_TR_INTEREST_RATE,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_TR_INTEREST_RATE,
    DEFAULT_TR_SCAN_INTERVAL,
    DOMAIN,
)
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

    async def async_step_tr_hint(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Let the user choose Native TR API (Recommended) or PSD2 Cash-only."""
        if user_input is not None:
            mode = str(user_input.get("tr_method", "native"))
            if mode == "psd2":
                return await self.async_step_eb_credentials()
            return await self.async_step_tr_native()

        return self.async_show_form(
            step_id="tr_hint",
            data_schema=vol.Schema(
                {
                    vol.Required("tr_method", default="native"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value="native",
                                    label="Trade Republic Native API (Recommended — Full Depot, Positions, Savings Plans, Exemption & App Push)",
                                ),
                                SelectOptionDict(
                                    value="psd2",
                                    label="Trade Republic PSD2 (Cash-only via Enable Banking)",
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

    async def async_step_reauth_confirm_tr_native(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle reauthentication for native Trade Republic entries."""
        if self._reauth_entry is not None and not getattr(self, "_tr_phone", ""):
            self._tr_phone = str(self._reauth_entry.data.get(CONF_TR_PHONE_NUMBER, ""))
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
    ) -> config_entries.ConfigFlowResult:
        """Persist native Trade Republic credentials for setup or reauth."""
        device_id = self._get_or_create_tr_device_id()
        if self._reauth_entry is not None:
            new_data = {
                **self._reauth_entry.data,
                CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE,
                CONF_TR_PHONE_NUMBER: self._tr_phone,
                CONF_TR_SESSION_TOKEN: session_token,
                CONF_TR_DEVICE_ID: device_id,
            }
            if self._tr_pin:
                new_data[CONF_PIN] = self._tr_pin
            if refresh_token:
                new_data[CONF_TR_REFRESH_TOKEN] = refresh_token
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
        }
        if refresh_token:
            data_out[CONF_TR_REFRESH_TOKEN] = refresh_token
        return self.async_create_entry(
            title=f"Trade Republic ({self._tr_phone})",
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
                    client = TradeRepublicAPIClient(phone, pin, session_token=sess_tok)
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
