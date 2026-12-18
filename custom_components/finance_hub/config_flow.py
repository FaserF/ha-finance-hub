"""Config flow and Options flow for FinTS Banking."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.update_coordinator import UpdateFailed

from .client import FinTSClient
from .config_flow_base import BaseConfigFlow
from .const import (
    CONF_BANK_CODE,
    CONF_BLZ,
    CONF_CONNECTION_TYPE,
    CONF_CUSTOMER_ID,
    CONF_LOGIN,
    CONF_PIN,
    CONF_PRODUCT_ID,
    CONF_SERVER,
    CONF_TR_PHONE_NUMBER,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_FINTS,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_PRODUCT_ID,
    DOMAIN,
)
from .enable_banking_flow import EnableBankingFlowMixin
from .fints_banks import (
    FINTS_PRESET_MAP,
    PSD2_ASPSP_NAMES,
    PSD2_BANK_PRESETS,
    async_get_fints_bank_map,
    extract_blz_from_iban,
    get_bank_login_hint,
)
from .helpers import mask_login
from .options_flow import FinTSOptionsFlowHandler  # noqa: F401
from .providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)
from .providers.flows import ProvidersFlowMixin
from .traderepublic_flow import TradeRepublicFlowMixin

_flow_section: Any = None
try:
    from homeassistant.data_entry_flow import section as _ha_section

    _flow_section = _ha_section
except ImportError:  # pragma: no cover - older HA fallback
    _flow_section = None

_LOGGER = logging.getLogger(__name__)


class FinTSConfigFlow(
    ProvidersFlowMixin,
    TradeRepublicFlowMixin,
    EnableBankingFlowMixin,
    BaseConfigFlow,
    domain=DOMAIN,
):
    """Handle a config flow for FinTS Banking & PSD2 Open Banking."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._reauth_entry: config_entries.ConfigEntry | None = None
        self._fints_preset_blz: str = ""
        self._fints_preset_server: str = ""
        self._fints_preset_name: str = ""
        self._eb_preset_bank: str = ""
        self._eb_preset_country: str = "DE"
        self._eb_data: dict[str, Any] = {}
        self._eb_aspsps: list[dict[str, Any]] = []
        self._eb_auth_url: str = ""
        self._tr_phone: str = ""
        self._tr_pin: str = ""
        self._tr_process_id: str | None = None
        self._tr_required_action: str = "DEVICE_CONFIRMATION"
        self._ff_email: str = ""
        self._ff_password: str = ""

    async def async_step_hub(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Auto-create the single standalone Wealth & Portfolio Hub entry."""
        await self.async_set_unique_id("portfolio_hub")
        self._abort_if_unique_id_configured()
        return await self.async_finish_with_privacy(
            title="Wealth & Portfolio Hub",
            data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_HUB},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Single-step universal search box: type an IBAN, BLZ, or bank/broker name."""
        bank_map = await async_get_fints_bank_map(self.hass)
        psd2_map = {p.key: p for p in PSD2_BANK_PRESETS}
        broker_quick_picks = [
            SelectOptionDict(
                value="psd2_traderepublic",
                label="⭐ Trade Republic (Native API / Depot & Cash)",
            ),
            SelectOptionDict(
                value="native_trading212",
                label="⭐ Trading 212 (Native API / Depot & Pies)",
            ),
            SelectOptionDict(
                value="native_alpaca",
                label="⭐ Alpaca Markets (Native API / Paper & Live)",
            ),
            SelectOptionDict(
                value="native_finanzfluss",
                label="⭐ Finanzfluss Copilot (Multi-Bank Aggregator)",
            ),
            SelectOptionDict(
                value="native_moneymanager",
                label="⭐ MoneyManager (PC Manager / Cash & Ledger)",
            ),
        ]
        popular_keys = (
            "ing",
            "dkb",
            "sparkasse",
            "volksbank",
            "commerzbank",
            "deutsche_bank",
            "postbank",
            "consorsbank",
            "psd2_revolut",
            "psd2_n26",
            "psd2_c24",
        )
        regular_banks = sorted(
            [
                *[p for k, p in bank_map.items() if k != "manual"],
                *[
                    p
                    for p in PSD2_BANK_PRESETS
                    if p.key not in ("psd2_other", "psd2_traderepublic")
                ],
            ],
            key=lambda p: p.label.lower(),
        )
        popular_opts: list[SelectOptionDict] = list(broker_quick_picks)
        seen_keys = {o["value"] for o in popular_opts}
        for pk in popular_keys:
            preset_obj = bank_map.get(pk) or psd2_map.get(pk)
            if preset_obj is not None and pk not in seen_keys:
                popular_opts.append(
                    SelectOptionDict(value=pk, label=f"⭐ {preset_obj.label}")
                )
                seen_keys.add(pk)
        remaining_opts = [
            SelectOptionDict(value=p.key, label=p.label)
            for p in regular_banks
            if p.key not in seen_keys
        ]
        all_opts = [
            *popular_opts,
            *remaining_opts,
            SelectOptionDict(value="psd2_other", label=psd2_map["psd2_other"].label),
            SelectOptionDict(value="manual", label=bank_map["manual"].label),
        ]

        if user_input is not None:
            key = str(user_input.get("bank_selection", "")).strip()
            if key == "__back__":
                return await self.async_step_user(None)
            q_low = key.lower()
            if key == "native_trading212" or q_low in (
                "trading 212",
                "trading212",
                "t212",
            ):
                return await self.async_step_trading212()
            if key == "native_alpaca" or q_low in ("alpaca", "alpaca markets"):
                return await self.async_step_alpaca()
            if key == "native_finanzfluss" or q_low in (
                "finanzfluss",
                "finanzfluss copilot",
            ):
                return await self.async_step_finanzfluss()
            if key == "native_moneymanager" or q_low in (
                "moneymanager",
                "money manager",
            ):
                return await self.async_step_moneymanager()
            if key == "psd2_traderepublic" or q_low in (
                "trade republic",
                "traderepublic",
                "tr",
            ):
                self._eb_preset_bank = "Trade Republic"
                self._eb_preset_country = "DE"
                return await self.async_step_tr_hint()
            if key in psd2_map:
                p = psd2_map[key]
                self._eb_preset_bank = PSD2_ASPSP_NAMES.get(key, "")
                self._eb_preset_country = p.country
                return await self.async_step_eb_credentials()
            preset = bank_map.get(key) or FINTS_PRESET_MAP.get(key)
            if preset is not None:
                self._fints_preset_blz = preset.bank_code
                self._fints_preset_server = preset.server
                self._fints_preset_name = preset.label.split(" (", 1)[0].strip()
                return await self.async_step_fints_setup()

            # Smart IBAN or 8-digit BLZ auto-detection
            detected_blz = extract_blz_from_iban(key)
            if detected_blz:
                blz_match = bank_map.get(f"blz_{detected_blz}") or next(
                    (b for b in bank_map.values() if b.bank_code == detected_blz),
                    None,
                )
                self._fints_preset_blz = detected_blz
                if blz_match is not None:
                    self._fints_preset_server = blz_match.server
                    self._fints_preset_name = blz_match.label.split(" (", 1)[0].strip()
                else:
                    self._fints_preset_server = ""
                    self._fints_preset_name = f"BLZ {detected_blz}"
                return await self.async_step_fints_setup()

            # DBF-style smart search: filter matching banks & brokers
            matches = sorted(
                [
                    b
                    for b in regular_banks
                    if q_low in b.label.lower() or q_low in b.bank_code.lower()
                ],
                key=lambda b: b.label.lower(),
            )
            if len(matches) == 1:
                m = matches[0]
                if m.key in psd2_map:
                    self._eb_preset_bank = PSD2_ASPSP_NAMES.get(m.key, "")
                    self._eb_preset_country = psd2_map[m.key].country
                    return await self.async_step_eb_credentials()
                self._fints_preset_blz = m.bank_code
                self._fints_preset_server = m.server
                self._fints_preset_name = m.label.split(" (", 1)[0].strip()
                return await self.async_step_fints_setup()
            back_opts = [
                SelectOptionDict(value="__back__", label="← Back (Change Search)"),
                *[SelectOptionDict(value=b.key, label=b.label) for b in matches[:40]],
                SelectOptionDict(
                    value="psd2_other", label=psd2_map["psd2_other"].label
                ),
                SelectOptionDict(value="manual", label=bank_map["manual"].label),
            ]
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema(
                    {
                        vol.Required(
                            "bank_selection",
                            default=matches[0].key if matches else "manual",
                        ): SelectSelector(
                            SelectSelectorConfig(
                                options=back_opts,
                                mode=SelectSelectorMode.DROPDOWN,
                                custom_value=True,
                            )
                        )
                    }
                ),
                errors={"base": "no_bank_found"} if not matches else {},
                description_placeholders={
                    "docs_url": "https://github.com/FaserF/ha-finance-hub#-supported-providers"
                },
            )

        schema = vol.Schema(
            {
                vol.Required("bank_selection", default="ing"): SelectSelector(
                    SelectSelectorConfig(
                        options=all_opts,
                        mode=SelectSelectorMode.DROPDOWN,
                        custom_value=True,
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            description_placeholders={
                "docs_url": "https://github.com/FaserF/ha-finance-hub#-supported-providers"
            },
        )

    @staticmethod
    def _is_valid_https_url(url: str) -> bool:
        parsed = urlparse(url.strip())
        return parsed.scheme == "https" and bool(parsed.netloc)

    async def async_step_fints_setup(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle FinTS 3.0 / HBCI credential setup with auto-filled BLZ/URL & collapsible advanced section."""
        errors: dict[str, str] = {}

        if user_input is not None:
            adv = user_input.get("advanced")
            adv_dict = adv if isinstance(adv, dict) else {}
            bank_code = str(
                user_input.get(CONF_BANK_CODE)
                or adv_dict.get(CONF_BANK_CODE)
                or self._fints_preset_blz
                or ""
            ).strip()
            login = str(user_input.get(CONF_LOGIN) or "").strip()
            pin = str(user_input.get(CONF_PIN) or "").strip()
            server = str(
                user_input.get(CONF_SERVER)
                or adv_dict.get(CONF_SERVER)
                or self._fints_preset_server
                or ""
            ).strip()
            customer_id = user_input.get(CONF_CUSTOMER_ID) or adv_dict.get(
                CONF_CUSTOMER_ID
            )
            if customer_id:
                customer_id = str(customer_id).strip()
            product_id = str(
                user_input.get(CONF_PRODUCT_ID)
                or adv_dict.get(CONF_PRODUCT_ID)
                or DEFAULT_PRODUCT_ID
            ).strip()

            if not self._is_valid_https_url(server):
                errors["base"] = "invalid_server_url"
            else:
                unique_id = f"{bank_code}_{login}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                client = FinTSClient(
                    hass=self.hass,
                    bank_code=bank_code,
                    login=login,
                    pin=pin,
                    server=server,
                    customer_id=customer_id,
                    product_id=product_id,
                )

                try:
                    await client.async_connect_and_test()
                except ConfigEntryAuthFailed:
                    errors["base"] = "invalid_auth"
                except (UpdateFailed, HomeAssistantError):
                    errors["base"] = "cannot_connect"
                except Exception:
                    _LOGGER.exception("Unexpected error validating FinTS credentials")
                    errors["base"] = "unknown"
                else:
                    label = self._fints_preset_name or f"FinTS {bank_code}"
                    return await self.async_finish_with_privacy(
                        title=f"{label} ({mask_login(login)})",
                        data={
                            CONF_CONNECTION_TYPE: CONNECTION_TYPE_FINTS,
                            CONF_BANK_CODE: bank_code,
                            CONF_LOGIN: login,
                            CONF_PIN: pin,
                            CONF_SERVER: server,
                            CONF_CUSTOMER_ID: customer_id,
                            CONF_PRODUCT_ID: product_id,
                        },
                    )

        auto_filled = bool(self._fints_preset_blz and self._fints_preset_server)
        fields: dict[Any, Any] = {}
        if not auto_filled:
            fields[vol.Required(CONF_BANK_CODE, default=self._fints_preset_blz)] = str
            fields[vol.Required(CONF_SERVER, default=self._fints_preset_server)] = str
        fields[vol.Required(CONF_LOGIN)] = str
        fields[vol.Required(CONF_PIN)] = TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        )
        advanced_fields: dict[Any, Any] = {}
        if auto_filled:
            advanced_fields[
                vol.Optional(CONF_BANK_CODE, default=self._fints_preset_blz)
            ] = str
            advanced_fields[
                vol.Optional(CONF_SERVER, default=self._fints_preset_server)
            ] = str
        advanced_fields[vol.Optional(CONF_CUSTOMER_ID)] = str
        advanced_fields[vol.Optional(CONF_PRODUCT_ID, default=DEFAULT_PRODUCT_ID)] = str

        if _flow_section is not None:
            fields[vol.Optional("advanced")] = _flow_section(
                vol.Schema(advanced_fields), {"collapsed": True}
            )
        else:
            fields.update(advanced_fields)

        login_hint = get_bank_login_hint(
            self._fints_preset_blz,
            self._fints_preset_name,
            self._fints_preset_server,
        )
        return self.async_show_form(
            step_id="fints_setup",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={
                "bank_name": self._fints_preset_name or "Your Bank",
                "login_hint": login_hint,
                "docs_url": "https://github.com/FaserF/ha-finance-hub#-supported-providers",
                "fints_portal_url": "https://www.fints.org/de/",
            },
        )

    async def async_step_import(
        self, import_data: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Import legacy configuration from YAML or migrated traderepublic entries."""
        if "__migrated_uid" in import_data:
            data_copy = dict(import_data)
            uid = str(data_copy.pop("__migrated_uid"))
            title = str(data_copy.pop("__migrated_title", uid))
            raw_opts = data_copy.pop("__migrated_options", None)
            opts = dict(raw_opts) if isinstance(raw_opts, dict) else {}
            await self.async_set_unique_id(uid)
            self._abort_if_unique_id_configured()
            return await self.async_finish_with_privacy(
                title=title, data=data_copy, options=opts
            )
        if import_data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_TR_NATIVE:
            phone = str(import_data.get(CONF_TR_PHONE_NUMBER) or "").strip()
            if not phone:
                return self.async_abort(reason="missing_parameters")
            await self.async_set_unique_id(f"tr_{phone}")
            self._abort_if_unique_id_configured()
            return await self.async_finish_with_privacy(
                title=f"Trade Republic ({phone})",
                data=dict(import_data),
            )
        bank_code = str(
            import_data.get("bank_identification_number")
            or import_data.get(CONF_BANK_CODE)
            or import_data.get(CONF_BLZ)
            or ""
        ).strip()
        login = str(
            import_data.get("username") or import_data.get(CONF_LOGIN) or ""
        ).strip()
        pin = str(import_data.get(CONF_PIN) or "").strip()
        server = str(
            import_data.get("url") or import_data.get(CONF_SERVER) or ""
        ).strip()
        customer_id = import_data.get(CONF_CUSTOMER_ID)
        if customer_id:
            customer_id = str(customer_id).strip()
        else:
            customer_id = ""
        product_id = str(import_data.get(CONF_PRODUCT_ID) or DEFAULT_PRODUCT_ID).strip()

        if not bank_code or not login or not pin or not server:
            _LOGGER.error(
                "Cannot import FinTS from YAML: missing required connection parameter(s)"
            )
            return self.async_abort(reason="missing_parameters")
        if not self._is_valid_https_url(server):
            _LOGGER.error("Cannot import FinTS from YAML: server URL must use https://")
            return self.async_abort(reason="invalid_server_url")

        unique_id = f"{bank_code}_{login}"
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()

        account_names: dict[str, str] = {}
        for acc in import_data.get("accounts", []):
            if isinstance(acc, dict) and "account" in acc:
                acc_key = str(acc["account"]).replace(" ", "").upper()
                acc_name = acc.get("name")
                if acc_name:
                    account_names[acc_key] = str(acc_name)

        entry_data: dict[str, Any] = {
            CONF_BANK_CODE: bank_code,
            CONF_LOGIN: login,
            CONF_PIN: pin,
            CONF_SERVER: server,
            CONF_CUSTOMER_ID: customer_id,
            CONF_PRODUCT_ID: product_id,
            "account_names": account_names,
        }

        client = FinTSClient(
            hass=self.hass,
            bank_code=bank_code,
            login=login,
            pin=pin,
            server=server,
            customer_id=customer_id,
            product_id=product_id,
        )

        try:
            await client.async_connect_and_test()
        except ConfigEntryAuthFailed:
            _LOGGER.error(
                "FinTS YAML import failed: Invalid PIN / authentication rejected by bank %s for user %s",
                bank_code,
                mask_login(login),
            )
            return self.async_abort(reason="invalid_auth")
        except Exception as err:
            _LOGGER.warning(
                "FinTS YAML import could not verify connection immediately (%s); proceeding with entry creation so coordinator can manage authentication",
                err,
            )

        return await self.async_finish_with_privacy(
            title=f"FinTS {bank_code} ({mask_login(login)})",
            data=entry_data,
            inline_accepted=True,
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Handle reauthentication upon expired or invalid credentials."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        if (
            self._reauth_entry is not None
            and self._reauth_entry.data.get(CONF_CONNECTION_TYPE)
            == CONNECTION_TYPE_ENABLE_BANKING
        ):
            self._eb_data = dict(self._reauth_entry.data)
            return await self._async_prepare_eb_auth({})
        if self._reauth_entry is not None:
            r_ctype = self._reauth_entry.data.get(CONF_CONNECTION_TYPE)
            if r_ctype == CONNECTION_TYPE_TR_NATIVE:
                return await self.async_step_reauth_confirm_tr_native()
            if r_ctype == CONNECTION_TYPE_TRADING212:
                return await self.async_step_trading212()
            if r_ctype == CONNECTION_TYPE_ALPACA:
                return await self.async_step_alpaca()
            if r_ctype == CONNECTION_TYPE_FINANZFLUSS:
                self._ff_email = str(self._reauth_entry.data.get("email") or "")
                return await self.async_step_finanzfluss()
            if r_ctype == CONNECTION_TYPE_MONEYMANAGER:
                return await self.async_step_moneymanager()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Confirm reauthentication with updated PIN."""
        errors: dict[str, str] = {}
        assert self._reauth_entry is not None

        if user_input is not None:
            new_pin = str(user_input[CONF_PIN]).strip()
            data = dict(self._reauth_entry.data)
            data[CONF_PIN] = new_pin

            client = FinTSClient(
                hass=self.hass,
                bank_code=data[CONF_BANK_CODE],
                login=data[CONF_LOGIN],
                pin=new_pin,
                server=data[CONF_SERVER],
                customer_id=data.get(CONF_CUSTOMER_ID),
                product_id=data.get(CONF_PRODUCT_ID, DEFAULT_PRODUCT_ID),
            )

            try:
                await client.async_connect_and_test()
            except ConfigEntryAuthFailed:
                errors["base"] = "invalid_auth"
            except (UpdateFailed, HomeAssistantError):
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during FinTS reauthentication")
                errors["base"] = "unknown"
            else:
                self.hass.config_entries.async_update_entry(
                    self._reauth_entry, data=data
                )
                await self.hass.config_entries.async_reload(self._reauth_entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        schema = vol.Schema(
            {
                vol.Required(CONF_PIN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                CONF_LOGIN: self._reauth_entry.data.get(CONF_LOGIN, ""),
                CONF_BANK_CODE: self._reauth_entry.data.get(CONF_BANK_CODE, ""),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> FinTSOptionsFlowHandler:
        """Get the options flow for this handler."""
        return FinTSOptionsFlowHandler(config_entry)
