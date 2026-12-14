"""Config flow and Options flow for FinTS Banking."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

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
from .const import (
    CONF_BANK_CODE,
    CONF_BLZ,
    CONF_CONNECTION_TYPE,
    CONF_CUSTOMER_ID,
    CONF_DISCOVER_TRADEREPUBLIC,
    CONF_DISCOVER_TRADING212,
    CONF_ENABLE_GRANULAR_ENTITIES,
    CONF_FETCH_TRANSACTIONS,
    CONF_INFLATION_MODE,
    CONF_INFLATION_RATE,
    CONF_LOGIN,
    CONF_MARIADB_DATABASE,
    CONF_MARIADB_ENABLED,
    CONF_MARIADB_HOST,
    CONF_MARIADB_PASSWORD,
    CONF_MARIADB_PORT,
    CONF_MARIADB_USER,
    CONF_PIN,
    CONF_PRODUCT_ID,
    CONF_SCAN_INTERVAL,
    CONF_SERVER,
    CONF_TAN_MEDIUM,
    CONF_TR_PHONE_NUMBER,
    CONF_TRANSACTION_DAYS,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_FINTS,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_FETCH_TRANSACTIONS,
    DEFAULT_INFLATION_MODE,
    DEFAULT_INFLATION_RATE,
    DEFAULT_MARIADB_DATABASE,
    DEFAULT_MARIADB_HOST,
    DEFAULT_MARIADB_PORT,
    DEFAULT_MARIADB_USER,
    DEFAULT_PRODUCT_ID,
    DEFAULT_PSD2_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TR_SCAN_INTERVAL,
    DEFAULT_TRANSACTION_DAYS,
    DOMAIN,
    MIN_PSD2_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    MIN_TR_SCAN_INTERVAL,
)
from .enable_banking_flow import EnableBankingFlowMixin
from .fints_banks import (
    FINTS_PRESET_MAP,
    PSD2_ASPSP_NAMES,
    PSD2_BANK_PRESETS,
    async_get_fints_bank_map,
)
from .hub_coordinator import (
    CONF_INCLUDED_FINTS_ENTRIES,
    ECB_DE_HICP_URL,
    HUB_COORDINATOR_KEY,
    async_fetch_ecb_rate,
)
from .traderepublic_flow import TradeRepublicFlowMixin

_LOGGER = logging.getLogger(__name__)


class FinTSConfigFlow(
    TradeRepublicFlowMixin,
    EnableBankingFlowMixin,
    config_entries.ConfigFlow,
    domain=DOMAIN,
):
    """Handle a config flow for FinTS Banking & PSD2 Open Banking."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._reauth_entry: config_entries.ConfigEntry | None = None
        self._fints_preset_blz: str = ""
        self._fints_preset_server: str = ""
        self._eb_preset_bank: str = ""
        self._eb_preset_country: str = "DE"
        self._eb_data: dict[str, Any] = {}
        self._eb_aspsps: list[dict[str, Any]] = []
        self._eb_auth_url: str = ""
        self._tr_phone: str = ""
        self._tr_pin: str = ""
        self._tr_process_id: str | None = None
        self._tr_required_action: str = "DEVICE_CONFIRMATION"

    async def async_step_hub(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Auto-create the single standalone Wealth & Portfolio Hub entry."""
        await self.async_set_unique_id("portfolio_hub")
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title="Wealth & Portfolio Hub",
            data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_HUB},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Let the user select any supported bank (FinTS 3.0 or PSD2) first."""
        bank_map = await async_get_fints_bank_map(self.hass)
        psd2_map = {p.key: p for p in PSD2_BANK_PRESETS}
        regular_banks = sorted(
            [
                *[p for k, p in bank_map.items() if k != "manual"],
                *[p for p in PSD2_BANK_PRESETS if p.key != "psd2_other"],
            ],
            key=lambda p: p.label.lower(),
        )
        all_banks = [
            *regular_banks,
            psd2_map["psd2_other"],
            bank_map["manual"],
        ]
        if user_input is not None:
            key = str(user_input.get("bank_selection", "")).strip()
            if key == "__back__":
                return await self.async_step_user(None)
            if key in psd2_map:
                p = psd2_map[key]
                self._eb_preset_bank = PSD2_ASPSP_NAMES.get(key, "")
                self._eb_preset_country = p.country
                if key == "psd2_traderepublic":
                    return await self.async_step_tr_hint()
                return await self.async_step_eb_credentials()
            preset = bank_map.get(key) or FINTS_PRESET_MAP.get(key)
            if preset is not None:
                self._fints_preset_blz = preset.bank_code
                self._fints_preset_server = preset.server
                return await self.async_step_fints_setup()
            # ha-db_infoscreen-style search: filter matching banks or show Back + Manual/Other
            q = key.lower()
            matches = sorted(
                [
                    b
                    for b in regular_banks
                    if q in b.label.lower() or q in b.bank_code.lower()
                ],
                key=lambda b: b.label.lower(),
            )
            if len(matches) == 1:
                m = matches[0]
                if m.key in psd2_map:
                    self._eb_preset_bank = PSD2_ASPSP_NAMES.get(m.key, "")
                    self._eb_preset_country = psd2_map[m.key].country
                    if m.key == "psd2_traderepublic":
                        return await self.async_step_tr_hint()
                    return await self.async_step_eb_credentials()
                self._fints_preset_blz = m.bank_code
                self._fints_preset_server = m.server
                return await self.async_step_fints_setup()
            back_opts = [
                SelectOptionDict(value="__back__", label="← Back (Change Search)"),
                *[SelectOptionDict(value=b.key, label=b.label) for b in matches],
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
                description_placeholders={
                    "docs_url": "https://github.com/FaserF/ha-fints#-supported-banks"
                },
            )

        opts = [SelectOptionDict(value=p.key, label=p.label) for p in all_banks]
        schema = vol.Schema(
            {
                vol.Required("bank_selection", default="ing"): SelectSelector(
                    SelectSelectorConfig(
                        options=opts,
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
                "docs_url": "https://github.com/FaserF/ha-fints#-supported-banks"
            },
        )

    async def async_step_fints_setup(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle FinTS 3.0 / HBCI credential setup."""
        errors: dict[str, str] = {}

        if user_input is not None:
            bank_code = str(user_input[CONF_BANK_CODE]).strip()
            login = str(user_input[CONF_LOGIN]).strip()
            pin = str(user_input[CONF_PIN]).strip()
            server = str(user_input[CONF_SERVER]).strip()
            customer_id = user_input.get(CONF_CUSTOMER_ID)
            if customer_id:
                customer_id = str(customer_id).strip()
            product_id = str(
                user_input.get(CONF_PRODUCT_ID) or DEFAULT_PRODUCT_ID
            ).strip()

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
                return self.async_create_entry(
                    title=f"FinTS {bank_code} ({login})",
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

        schema = vol.Schema(
            {
                vol.Required(CONF_BANK_CODE, default=self._fints_preset_blz): str,
                vol.Required(CONF_LOGIN): str,
                vol.Required(CONF_PIN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_SERVER, default=self._fints_preset_server): str,
                vol.Optional(CONF_CUSTOMER_ID): str,
                vol.Optional(CONF_PRODUCT_ID, default=DEFAULT_PRODUCT_ID): str,
            }
        )

        return self.async_show_form(
            step_id="fints_setup",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "docs_url": "https://github.com/FaserF/ha-fints#-supported-banks",
                "fints_portal_url": "https://www.fints.org/de/",
            },
        )

    async def async_step_import(
        self, import_data: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Import legacy configuration from YAML or migrated traderepublic entries."""
        if import_data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_TR_NATIVE:
            phone = str(import_data.get(CONF_TR_PHONE_NUMBER) or "").strip()
            if not phone:
                return self.async_abort(reason="missing_parameters")
            await self.async_set_unique_id(f"tr_{phone}")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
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
                login,
            )
            return self.async_abort(reason="invalid_auth")
        except Exception as err:
            _LOGGER.warning(
                "FinTS YAML import could not verify connection immediately (%s); proceeding with entry creation so coordinator can manage authentication",
                err,
            )

        return self.async_create_entry(
            title=f"FinTS {bank_code} ({login})",
            data=entry_data,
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
        if (
            self._reauth_entry is not None
            and self._reauth_entry.data.get(CONF_CONNECTION_TYPE)
            == CONNECTION_TYPE_TR_NATIVE
        ):
            return await self.async_step_reauth_confirm_tr_native()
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


class FinTSOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options for FinTS Banking."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize options flow."""
        super().__init__()
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Manage the FinTS options."""
        hub_coord = self.hass.data.get(DOMAIN, {}).get(HUB_COORDINATOR_KEY)
        if user_input is not None:
            updated = dict(user_input)
            if updated.get(CONF_INFLATION_MODE, DEFAULT_INFLATION_MODE) == "auto":
                live_rate = await async_fetch_ecb_rate(self.hass, ECB_DE_HICP_URL)
                if live_rate is not None:
                    updated[CONF_INFLATION_RATE] = live_rate
                    if hub_coord is not None:
                        hub_coord.history_store.data["inflation_cache"] = {
                            "rate": live_rate,
                            "fetched_at": datetime.now(UTC).isoformat(),
                            "source": "ECB (DE HICP)",
                        }
                        await hub_coord.history_store.async_save()
            return self.async_create_entry(title="", data=updated)

        is_psd2 = (
            self._config_entry.data.get(CONF_CONNECTION_TYPE)
            == CONNECTION_TYPE_ENABLE_BANKING
        )
        is_tr_native = (
            self._config_entry.data.get(CONF_CONNECTION_TYPE)
            == CONNECTION_TYPE_TR_NATIVE
        )
        default_interval = (
            DEFAULT_TR_SCAN_INTERVAL
            if is_tr_native
            else (DEFAULT_PSD2_SCAN_INTERVAL if is_psd2 else DEFAULT_SCAN_INTERVAL)
        )
        min_interval = (
            MIN_TR_SCAN_INTERVAL
            if is_tr_native
            else (MIN_PSD2_SCAN_INTERVAL if is_psd2 else MIN_SCAN_INTERVAL)
        )
        current_interval = self._config_entry.options.get(
            CONF_SCAN_INTERVAL,
            self._config_entry.data.get(CONF_SCAN_INTERVAL, default_interval),
        )
        current_product_id = self._config_entry.options.get(
            CONF_PRODUCT_ID,
            self._config_entry.data.get(CONF_PRODUCT_ID, DEFAULT_PRODUCT_ID),
        )
        current_tan_medium = self._config_entry.options.get(
            CONF_TAN_MEDIUM,
            self._config_entry.data.get(CONF_TAN_MEDIUM, ""),
        )

        current_days = self._config_entry.options.get(
            CONF_TRANSACTION_DAYS,
            self._config_entry.data.get(
                CONF_TRANSACTION_DAYS, DEFAULT_TRANSACTION_DAYS
            ),
        )

        detected_labels: list[str] = []
        fints_entries = [
            e
            for e in self.hass.config_entries.async_entries(DOMAIN)
            if e.disabled_by is None
        ]
        tr_entries = [
            e
            for e in self.hass.config_entries.async_entries("traderepublic")
            if e.disabled_by is None
        ]
        t212_entries = [
            e
            for e in self.hass.config_entries.async_entries("trading212")
            if e.disabled_by is None
        ]
        if fints_entries:
            detected_labels.extend(
                e.title or f"FinTS ({e.entry_id[:6]})" for e in fints_entries
            )
        if tr_entries:
            detected_labels.extend(e.title or "Trade Republic" for e in tr_entries)
        if t212_entries:
            detected_labels.extend(e.title or "Trading 212" for e in t212_entries)
        detected_summary = (
            ", ".join(detected_labels) if detected_labels else "None detected"
        )

        fints_options = [
            SelectOptionDict(
                value=e.entry_id,
                label=str(e.title or f"FinTS ({e.entry_id[:6]})"),
            )
            for e in fints_entries
        ]
        default_included = self._config_entry.options.get(
            CONF_INCLUDED_FINTS_ENTRIES,
            [e.entry_id for e in fints_entries],
        )

        schema_dict: dict[Any, Any] = {
            vol.Optional(
                CONF_SCAN_INTERVAL,
                default=max(current_interval, min_interval),
            ): vol.All(vol.Coerce(int), vol.Range(min=min_interval)),
            vol.Optional(
                CONF_TRANSACTION_DAYS,
                default=max(current_days, 1),
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=365)),
            vol.Optional(
                CONF_FETCH_TRANSACTIONS,
                default=self._config_entry.options.get(
                    CONF_FETCH_TRANSACTIONS, DEFAULT_FETCH_TRANSACTIONS
                ),
            ): bool,
            vol.Optional(
                CONF_PRODUCT_ID,
                default=current_product_id,
            ): str,
            vol.Optional(
                CONF_TAN_MEDIUM,
                default=current_tan_medium,
            ): str,
        }
        opts = self._config_entry.options
        if fints_options:
            schema_dict[
                vol.Optional(CONF_INCLUDED_FINTS_ENTRIES, default=default_included)
            ] = SelectSelector(
                SelectSelectorConfig(
                    options=fints_options,
                    multiple=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )
        if tr_entries:
            schema_dict[
                vol.Optional(
                    CONF_DISCOVER_TRADEREPUBLIC,
                    default=opts.get(CONF_DISCOVER_TRADEREPUBLIC, True),
                )
            ] = bool
        if t212_entries:
            schema_dict[
                vol.Optional(
                    CONF_DISCOVER_TRADING212,
                    default=opts.get(CONF_DISCOVER_TRADING212, True),
                )
            ] = bool

        current_inflation_mode = opts.get(CONF_INFLATION_MODE, DEFAULT_INFLATION_MODE)
        current_inflation_rate = opts.get(CONF_INFLATION_RATE, DEFAULT_INFLATION_RATE)
        if current_inflation_mode == "auto":
            live_rate = await async_fetch_ecb_rate(self.hass, ECB_DE_HICP_URL)
            if live_rate is not None:
                current_inflation_rate = live_rate
            elif hub_coord is not None:
                cached = hub_coord.history_store.data.get("inflation_cache")
                if isinstance(cached, dict) and "rate" in cached:
                    current_inflation_rate = float(cached["rate"])

        schema_dict[
            vol.Optional(CONF_INFLATION_MODE, default=current_inflation_mode)
        ] = SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value="auto", label="Auto (ECB Germany HICP)"),
                    SelectOptionDict(value="manual", label="Manual fixed rate"),
                ],
                mode=SelectSelectorMode.DROPDOWN,
            )
        )
        schema_dict[
            vol.Optional(CONF_INFLATION_RATE, default=current_inflation_rate)
        ] = vol.All(vol.Coerce(float), vol.Range(min=0.0, max=50.0))
        schema_dict[
            vol.Optional(
                CONF_ENABLE_GRANULAR_ENTITIES,
                default=opts.get(CONF_ENABLE_GRANULAR_ENTITIES, False),
            )
        ] = bool
        schema_dict[
            vol.Optional(
                CONF_MARIADB_ENABLED, default=opts.get(CONF_MARIADB_ENABLED, False)
            )
        ] = bool
        schema_dict[
            vol.Optional(
                CONF_MARIADB_HOST,
                default=self._config_entry.options.get(
                    CONF_MARIADB_HOST, DEFAULT_MARIADB_HOST
                ),
            )
        ] = str
        schema_dict[
            vol.Optional(
                CONF_MARIADB_PORT,
                default=self._config_entry.options.get(
                    CONF_MARIADB_PORT, DEFAULT_MARIADB_PORT
                ),
            )
        ] = vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))
        schema_dict[
            vol.Optional(
                CONF_MARIADB_DATABASE,
                default=self._config_entry.options.get(
                    CONF_MARIADB_DATABASE, DEFAULT_MARIADB_DATABASE
                ),
            )
        ] = str
        schema_dict[
            vol.Optional(
                CONF_MARIADB_USER,
                default=self._config_entry.options.get(
                    CONF_MARIADB_USER, DEFAULT_MARIADB_USER
                ),
            )
        ] = str
        schema_dict[
            vol.Optional(
                CONF_MARIADB_PASSWORD,
                default=self._config_entry.options.get(CONF_MARIADB_PASSWORD, ""),
            )
        ] = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema_dict),
            description_placeholders={"detected_integrations": detected_summary},
        )
