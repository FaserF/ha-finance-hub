"""Config & reauth flow mixin for Trading 212, Alpaca Markets & Finanzfluss."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from ..const import CONF_CONNECTION_TYPE
from . import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)
from .alpaca import AlpacaAuthError, AlpacaClient
from .finanzfluss import (
    FinanzflussAuthError,
    FinanzflussClient,
    FinanzflussOTPRequired,
)
from .moneymanager import (
    DEFAULT_MM_HOST,
    DEFAULT_MM_PORT,
    MoneyManagerApiClient,
    MoneyManagerAuthError,
)
from .trading212 import (
    Trading212AuthError,
    Trading212Client,
    Trading212PermissionError,
)

_LOGGER = logging.getLogger(__name__)


class ProvidersFlowMixin:
    """Config & reauth flow steps for Trading 212, Alpaca, and Finanzfluss."""

    if TYPE_CHECKING:
        hass: Any
        _reauth_entry: config_entries.ConfigEntry | None
        _ff_email: str
        _ff_password: str

        def async_show_form(self, **kwargs: Any) -> config_entries.ConfigFlowResult: ...
        def async_create_entry(
            self, **kwargs: Any
        ) -> config_entries.ConfigFlowResult: ...
        def async_abort(self, **kwargs: Any) -> config_entries.ConfigFlowResult: ...
        async def async_set_unique_id(self, unique_id: str | None = None) -> Any: ...
        def _abort_if_unique_id_configured(self, **kwargs: Any) -> None: ...

    async def async_step_trading212(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Configure or reauth Trading 212."""
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = str(user_input.get("api_key") or "").strip()
            api_secret = str(user_input.get("api_secret") or "").strip()
            env = str(user_input.get("environment") or "live")
            client = Trading212Client(
                async_get_clientsession(self.hass), api_key, api_secret, env=env
            )
            try:
                info = await client.verify()
                acc_id = str(info.get("id") or api_key[:8])
                existing_poll = (
                    self._reauth_entry.options.get(
                        "poll_interval", self._reauth_entry.data.get("poll_interval", 300)
                    )
                    if self._reauth_entry is not None
                    else 300
                )
                data_out = {
                    CONF_CONNECTION_TYPE: CONNECTION_TYPE_TRADING212,
                    "api_key": api_key,
                    "api_secret": api_secret,
                    "environment": env,
                    "poll_interval": max(60, int(existing_poll or 300)),
                }
                if self._reauth_entry is not None:
                    from ..config_flow_fints import clear_auth_repair_issues

                    clear_auth_repair_issues(self.hass, self._reauth_entry.entry_id)
                    self.hass.config_entries.async_update_entry(
                        self._reauth_entry, data={**self._reauth_entry.data, **data_out}
                    )
                    await self.hass.config_entries.async_reload(
                        self._reauth_entry.entry_id
                    )
                    return self.async_abort(reason="reauth_successful")
                await self.async_set_unique_id(f"t212_{acc_id}_{env}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Trading 212 ({env.title()})", data=data_out
                )
            except Trading212AuthError:
                errors["base"] = "invalid_auth"
            except Trading212PermissionError:
                errors["base"] = "insufficient_permissions"
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Trading 212 setup error: %s", err)
                errors["base"] = "cannot_connect"

        default_env = (
            str(self._reauth_entry.data.get("environment") or "live")
            if self._reauth_entry is not None
            else "live"
        )
        return self.async_show_form(
            step_id="trading212",
            data_schema=vol.Schema(
                {
                    vol.Required("api_key"): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Required("api_secret"): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Required("environment", default=default_env): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value="live", label="Live"),
                                SelectOptionDict(value="demo", label="Demo / Practice"),
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_alpaca(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Configure or reauth Alpaca Markets (Paper Trading default)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            key_id = str(user_input.get("api_key_id") or "").strip()
            secret = str(user_input.get("api_secret_key") or "").strip()
            mode = str(user_input.get("trading_mode") or "paper")
            client = AlpacaClient(
                async_get_clientsession(self.hass), key_id, secret, mode=mode
            )
            try:
                acc = await client.verify()
                acc_id = str(acc.get("id") or key_id[:8])
                data_out = {
                    CONF_CONNECTION_TYPE: CONNECTION_TYPE_ALPACA,
                    "api_key_id": key_id,
                    "api_secret_key": secret,
                    "trading_mode": mode,
                    "update_interval": 60,
                }
                if self._reauth_entry is not None:
                    from ..config_flow_fints import clear_auth_repair_issues

                    clear_auth_repair_issues(self.hass, self._reauth_entry.entry_id)
                    self.hass.config_entries.async_update_entry(
                        self._reauth_entry, data={**self._reauth_entry.data, **data_out}
                    )
                    await self.hass.config_entries.async_reload(
                        self._reauth_entry.entry_id
                    )
                    return self.async_abort(reason="reauth_successful")
                await self.async_set_unique_id(f"alpaca_{acc_id}_{mode}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Alpaca Markets ({mode.title()})", data=data_out
                )
            except AlpacaAuthError:
                errors["base"] = "invalid_auth"
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Alpaca setup error: %s", err)
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="alpaca",
            data_schema=vol.Schema(
                {
                    vol.Required("api_key_id"): str,
                    vol.Required("api_secret_key"): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Required("trading_mode", default="paper"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value="paper", label="Paper Trading (Recommended)"
                                ),
                                SelectOptionDict(value="live", label="Live Trading"),
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_finanzfluss(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Configure or reauth Finanzfluss Copilot."""
        errors: dict[str, str] = {}
        if user_input is not None:
            email = str(user_input.get("email") or "").strip()
            password = str(user_input.get("password") or "")
            otp = str(user_input.get("otp_code") or "").strip() or None
            client = FinanzflussClient(async_get_clientsession(self.hass))
            try:
                res = await client.login(email, password, otp_code=otp)
                data_out = {
                    CONF_CONNECTION_TYPE: CONNECTION_TYPE_FINANZFLUSS,
                    "email": email,
                    "password": password,
                    "ff_access_token": res.get("accessToken")
                    or res.get("ffAccessToken")
                    or "",
                    "wapi_access_token": res.get("wapiAccessToken") or "",
                    "refresh_token": res.get("refreshToken") or "",
                    "scan_interval": 86400,
                }
                if self._reauth_entry is not None:
                    from ..config_flow_fints import clear_auth_repair_issues

                    clear_auth_repair_issues(self.hass, self._reauth_entry.entry_id)
                    self.hass.config_entries.async_update_entry(
                        self._reauth_entry, data={**self._reauth_entry.data, **data_out}
                    )
                    await self.hass.config_entries.async_reload(
                        self._reauth_entry.entry_id
                    )
                    return self.async_abort(reason="reauth_successful")
                await self.async_set_unique_id(f"finanzfluss_{email.lower()}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Finanzfluss ({email})", data=data_out
                )
            except FinanzflussOTPRequired:
                self._ff_email = email
                self._ff_password = password
                return await self.async_step_finanzfluss_otp()
            except FinanzflussAuthError:
                errors["base"] = "invalid_auth"
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Finanzfluss setup error: %s", err)
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="finanzfluss",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "email", default=getattr(self, "_ff_email", "") or ""
                    ): str,
                    vol.Required("password"): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_finanzfluss_otp(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle optional 2FA OTP step for Finanzfluss."""
        if user_input is not None:
            return await self.async_step_finanzfluss(
                {
                    "email": getattr(self, "_ff_email", ""),
                    "password": getattr(self, "_ff_password", ""),
                    "otp_code": user_input.get("otp_code", ""),
                }
            )
        return self.async_show_form(
            step_id="finanzfluss_otp",
            data_schema=vol.Schema({vol.Required("otp_code"): str}),
        )

    async def async_step_moneymanager(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Configure or reauth MoneyManager PC Manager."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = str(user_input.get("host") or DEFAULT_MM_HOST).strip()
            port = int(user_input.get("port") or DEFAULT_MM_PORT)
            passcode = str(user_input.get("passcode") or "").strip()
            use_ssl = bool(user_input.get("use_ssl", False))
            client = MoneyManagerApiClient(
                host=host,
                port=port,
                passcode=passcode or None,
                use_ssl=use_ssl,
                session=async_get_clientsession(self.hass),
            )
            try:
                if await client.test_connection():
                    data_out = {
                        CONF_CONNECTION_TYPE: CONNECTION_TYPE_MONEYMANAGER,
                        "host": host,
                        "port": port,
                        "passcode": passcode,
                        "use_ssl": use_ssl,
                    }
                    if self._reauth_entry is not None:
                        from ..config_flow_fints import clear_auth_repair_issues

                        clear_auth_repair_issues(self.hass, self._reauth_entry.entry_id)
                        self.hass.config_entries.async_update_entry(
                            self._reauth_entry,
                            data={**self._reauth_entry.data, **data_out},
                        )
                        await self.hass.config_entries.async_reload(
                            self._reauth_entry.entry_id
                        )
                        return self.async_abort(reason="reauth_successful")
                    await self.async_set_unique_id(f"moneymanager_{host}_{port}")
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=f"MoneyManager ({host})", data=data_out
                    )
                errors["base"] = "cannot_connect"
            except MoneyManagerAuthError:
                errors["base"] = "invalid_auth"
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("MoneyManager setup error: %s", err)
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="moneymanager",
            data_schema=vol.Schema(
                {
                    vol.Required("host", default=DEFAULT_MM_HOST): str,
                    vol.Required("port", default=DEFAULT_MM_PORT): int,
                    vol.Optional("passcode", default=""): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Optional("use_ssl", default=False): bool,
                }
            ),
            errors=errors,
        )
