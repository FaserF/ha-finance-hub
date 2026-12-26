"""Helper builders and selectors for FinTSConfigFlow."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import issue_registry as ir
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
    CONF_CONNECTION_TYPE,
    CONF_CUSTOMER_ID,
    CONF_LOGIN,
    CONF_PIN,
    CONF_PRODUCT_ID,
    CONF_SERVER,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_PRODUCT_ID,
    DOMAIN,
)
from .providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)

_LOGGER = logging.getLogger(__name__)


def clear_auth_repair_issues(
    hass: Any, entry_id: str, *, include_psd2_expiring: bool = False
) -> None:
    """Delete stale custom auth repair issues when native reauth starts or succeeds."""
    ir.async_delete_issue(hass, DOMAIN, f"auth_renewal_required_{entry_id}")
    if include_psd2_expiring:
        ir.async_delete_issue(hass, DOMAIN, f"psd2_consent_expiring_{entry_id}")


class FinTSReconfigureFlowMixin:
    """Provide HA 2026+ async_step_reconfigure support for FinTS & provider entries."""

    if TYPE_CHECKING:
        hass: Any
        _reauth_entry: config_entries.ConfigEntry | None
        _eb_data: dict[str, Any]
        _ff_email: str

        def _get_reconfigure_entry(self) -> config_entries.ConfigEntry: ...
        def async_show_form(self, **kwargs: Any) -> config_entries.ConfigFlowResult: ...
        def async_abort(self, **kwargs: Any) -> config_entries.ConfigFlowResult: ...
        async def _async_prepare_eb_auth(
            self, errors: dict[str, str]
        ) -> config_entries.ConfigFlowResult: ...
        async def async_step_reauth_confirm_tr_native(
            self, user_input: dict[str, Any] | None = None
        ) -> config_entries.ConfigFlowResult: ...
        async def async_step_trading212(
            self, user_input: dict[str, Any] | None = None
        ) -> config_entries.ConfigFlowResult: ...
        async def async_step_alpaca(
            self, user_input: dict[str, Any] | None = None
        ) -> config_entries.ConfigFlowResult: ...
        async def async_step_finanzfluss(
            self, user_input: dict[str, Any] | None = None
        ) -> config_entries.ConfigFlowResult: ...
        async def async_step_moneymanager(
            self, user_input: dict[str, Any] | None = None
        ) -> config_entries.ConfigFlowResult: ...

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Reconfigure an existing banking or broker config entry."""
        entry = self._get_reconfigure_entry()
        ctype = entry.data.get(CONF_CONNECTION_TYPE)
        if ctype == CONNECTION_TYPE_ENABLE_BANKING:
            self._reauth_entry = entry
            self._eb_data = dict(entry.data)
            return await self._async_prepare_eb_auth({})
        if ctype == CONNECTION_TYPE_TR_NATIVE:
            self._reauth_entry = entry
            return await self.async_step_reauth_confirm_tr_native()
        if ctype == CONNECTION_TYPE_TRADING212:
            self._reauth_entry = entry
            return await self.async_step_trading212()
        if ctype == CONNECTION_TYPE_ALPACA:
            self._reauth_entry = entry
            return await self.async_step_alpaca()
        if ctype == CONNECTION_TYPE_FINANZFLUSS:
            self._reauth_entry = entry
            self._ff_email = str(entry.data.get("email") or "")
            return await self.async_step_finanzfluss()
        if ctype == CONNECTION_TYPE_MONEYMANAGER:
            self._reauth_entry = entry
            return await self.async_step_moneymanager()

        errors: dict[str, str] = {}
        current = entry.data
        if user_input is not None:
            bank_code = str(
                user_input.get(CONF_BANK_CODE) or current.get(CONF_BANK_CODE, "")
            ).strip()
            login = str(
                user_input.get(CONF_LOGIN) or current.get(CONF_LOGIN, "")
            ).strip()
            new_pin = str(user_input.get(CONF_PIN) or "").strip()
            pin = new_pin if new_pin else str(current.get(CONF_PIN, ""))
            server = str(
                user_input.get(CONF_SERVER) or current.get(CONF_SERVER, "")
            ).strip()
            customer_id = str(
                user_input.get(CONF_CUSTOMER_ID)
                if CONF_CUSTOMER_ID in user_input
                else current.get(CONF_CUSTOMER_ID, "")
            ).strip()
            product_id = str(
                user_input.get(CONF_PRODUCT_ID)
                or current.get(CONF_PRODUCT_ID, DEFAULT_PRODUCT_ID)
            ).strip()

            parsed = urlparse(server)
            if parsed.scheme != "https" or not parsed.netloc:
                errors[CONF_SERVER] = "invalid_server_url"
            else:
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
                    _LOGGER.exception("Unexpected error during FinTS reconfiguration")
                    errors["base"] = "unknown"
                else:
                    updated = {
                        **current,
                        CONF_BANK_CODE: bank_code,
                        CONF_LOGIN: login,
                        CONF_PIN: pin,
                        CONF_SERVER: server,
                        CONF_CUSTOMER_ID: customer_id,
                        CONF_PRODUCT_ID: product_id,
                    }
                    clear_auth_repair_issues(self.hass, entry.entry_id)
                    self.hass.config_entries.async_update_entry(entry, data=updated)
                    await self.hass.config_entries.async_reload(entry.entry_id)
                    return self.async_abort(reason="reconfigure_successful")

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_BANK_CODE, default=str(current.get(CONF_BANK_CODE, ""))
                ): str,
                vol.Required(
                    CONF_LOGIN, default=str(current.get(CONF_LOGIN, ""))
                ): str,
                vol.Optional(CONF_PIN, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(
                    CONF_SERVER, default=str(current.get(CONF_SERVER, ""))
                ): str,
                vol.Optional(
                    CONF_CUSTOMER_ID, default=str(current.get(CONF_CUSTOMER_ID, ""))
                ): str,
                vol.Optional(
                    CONF_PRODUCT_ID,
                    default=str(current.get(CONF_PRODUCT_ID, DEFAULT_PRODUCT_ID)),
                ): str,
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            errors=errors,
        )

_BROKER_QUICK_PICKS = (
    ("psd2_traderepublic", "⭐ Trade Republic (Native API / Depot & Cash)"),
    ("native_trading212", "⭐ Trading 212 (Native API / Depot & Pies)"),
    ("native_alpaca", "⭐ Alpaca Markets (Native API / Paper & Live)"),
    ("native_finanzfluss", "⭐ Finanzfluss Copilot (Multi-Bank Aggregator)"),
    ("native_moneymanager", "⭐ MoneyManager (PC Manager / Cash & Ledger)"),
)

_POPULAR_KEYS = (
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


def build_user_bank_catalog(
    bank_map: dict[str, Any], psd2_bank_presets: list[Any]
) -> tuple[dict[str, Any], list[Any], list[SelectOptionDict]]:
    """Build PSD2 lookup map, sortable bank list, and dropdown options."""
    psd2_map = {p.key: p for p in psd2_bank_presets}
    regular_banks = sorted(
        [
            *[p for k, p in bank_map.items() if k != "manual"],
            *[
                p
                for p in psd2_bank_presets
                if p.key not in ("psd2_other", "psd2_traderepublic")
            ],
        ],
        key=lambda p: p.label.lower(),
    )
    popular_opts = [
        SelectOptionDict(value=val, label=label) for val, label in _BROKER_QUICK_PICKS
    ]
    seen_keys = {o["value"] for o in popular_opts}
    for pk in _POPULAR_KEYS:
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
    return psd2_map, regular_banks, all_opts


def build_bank_selection_schema(
    options: list[SelectOptionDict], default: str = "ing"
) -> vol.Schema:
    """Build bank/broker dropdown selector schema."""
    return vol.Schema(
        {
            vol.Required("bank_selection", default=default): SelectSelector(
                SelectSelectorConfig(
                    options=options,
                    mode=SelectSelectorMode.DROPDOWN,
                    custom_value=True,
                )
            )
        }
    )


def build_fints_setup_schema(
    preset_blz: str,
    preset_server: str,
    flow_section: Any = None,
) -> vol.Schema:
    """Build FinTS 3.0 credential schema with optional collapsible advanced section."""
    auto_filled = bool(preset_blz and preset_server)
    fields: dict[Any, Any] = {}
    if not auto_filled:
        fields[vol.Required(CONF_BANK_CODE, default=preset_blz)] = str
        fields[vol.Required(CONF_SERVER, default=preset_server)] = str
    fields[vol.Required(CONF_LOGIN)] = str
    fields[vol.Required(CONF_PIN)] = TextSelector(
        TextSelectorConfig(type=TextSelectorType.PASSWORD)
    )
    advanced_fields: dict[Any, Any] = {}
    if auto_filled:
        advanced_fields[vol.Optional(CONF_BANK_CODE, default=preset_blz)] = str
        advanced_fields[vol.Optional(CONF_SERVER, default=preset_server)] = str
    advanced_fields[vol.Optional(CONF_CUSTOMER_ID)] = str
    advanced_fields[vol.Optional(CONF_PRODUCT_ID, default=DEFAULT_PRODUCT_ID)] = str

    if flow_section is not None:
        fields[vol.Optional("advanced")] = flow_section(
            vol.Schema(advanced_fields), {"collapsed": True}
        )
    else:
        fields.update(advanced_fields)
    return vol.Schema(fields)


def parse_fints_import_fields(import_data: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized FinTS connection fields and account names from YAML import data."""
    from .const import CONF_BLZ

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
    server = str(import_data.get("url") or import_data.get(CONF_SERVER) or "").strip()
    customer_id = str(import_data.get(CONF_CUSTOMER_ID) or "").strip()
    product_id = str(import_data.get(CONF_PRODUCT_ID) or DEFAULT_PRODUCT_ID).strip()

    account_names: dict[str, str] = {}
    for acc in import_data.get("accounts", []):
        if isinstance(acc, dict) and "account" in acc:
            acc_key = str(acc["account"]).replace(" ", "").upper()
            acc_name = acc.get("name")
            if acc_name:
                account_names[acc_key] = str(acc_name)

    return {
        CONF_BANK_CODE: bank_code,
        CONF_LOGIN: login,
        CONF_PIN: pin,
        CONF_SERVER: server,
        CONF_CUSTOMER_ID: customer_id,
        CONF_PRODUCT_ID: product_id,
        "account_names": account_names,
    }
