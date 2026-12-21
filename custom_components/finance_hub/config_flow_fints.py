"""Helper builders and selectors for FinTSConfigFlow."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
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
    CONF_BANK_CODE,
    CONF_CUSTOMER_ID,
    CONF_LOGIN,
    CONF_PIN,
    CONF_PRODUCT_ID,
    CONF_SERVER,
    DEFAULT_PRODUCT_ID,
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
