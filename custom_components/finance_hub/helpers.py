"""Helper functions for the FinTS Banking integration."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlencode

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import ChildDeviceInfo, DeviceInfo

from .const import CONF_BANK_CODE, CONF_LOGIN, CONF_PIN, DOMAIN

_LOGGER = logging.getLogger(__name__)

_CACHED_VERSION: str | None = None


def get_integration_version(hass: HomeAssistant) -> str:
    """Return the integration version without blocking the event loop."""
    global _CACHED_VERSION
    if _CACHED_VERSION is not None:
        return _CACHED_VERSION

    # Try HA integration manifest loader first (non-blocking)
    try:
        if hasattr(hass, "data") and "custom_components" in hass.data:
            comp = hass.data["custom_components"].get(DOMAIN)
            if comp and hasattr(comp, "manifest"):
                _CACHED_VERSION = comp.manifest.get("version", "1.0.0")
                return _CACHED_VERSION
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Could not read integration manifest version: %s", err)

    _CACHED_VERSION = "1.0.0"
    return _CACHED_VERSION


def mask_iban(iban: str | None) -> str:
    """Mask an IBAN for secure display, keeping only the country/checksum prefix and last 4 digits."""
    if not iban or len(iban) < 8:
        return "****"
    country_prefix = iban[:4]
    suffix = iban[-4:]
    masked_middle = "*" * (len(iban) - 8)
    # Format with spaces every 4 characters
    full = country_prefix + masked_middle + suffix
    return " ".join(full[i : i + 4] for i in range(0, len(full), 4))


def mask_login(login: str | None) -> str:
    """Mask an online banking login/username for safe display and logging."""
    val = str(login or "").strip()
    if not val:
        return ""
    if len(val) <= 4:
        return "****"
    return f"{val[:2]}{'*' * max(2, len(val) - 4)}{val[-2:]}"


def mask_phone(phone: str | None) -> str:
    """Mask a phone number keeping only country prefix and last 2 digits."""
    val = str(phone or "").strip()
    if not val:
        return ""
    if len(val) <= 5:
        return "****"
    return f"{val[:3]}{'*' * max(3, len(val) - 5)}{val[-2:]}"


def sanitize_connection_title(title: str, conn_type: str = "") -> str:
    """Format a user-friendly connection title without leaking phones, emails, IPs, or tech slugs."""
    import re

    from .dedup import canonical_institution_name

    raw = str(title or "").strip()
    if not raw:
        return conn_type or "Connection"
    # Strip parenthetical PII/IP/technical tags
    cleaned = re.sub(r"\([^)]*\)", "", raw).strip()
    # Strip standalone emails, phones, and IPv4 addresses
    cleaned = re.sub(r"\S+@\S+\.\S+", "", cleaned)
    cleaned = re.sub(r"\+\d[\d\s\-]{5,}", "", cleaned)
    cleaned = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "", cleaned)
    # Strip FinTS numeric bank codes like "FinTS 50010517"
    if re.match(r"^fints\s+\d+$", cleaned, re.I):
        if "50010517" in cleaned:
            return "ING"
        return "FinTS Bank"
    cleaned = " ".join(cleaned.split()).strip(" -·")
    if not cleaned:
        return conn_type or "Connection"
    return canonical_institution_name(cleaned)


def sanitize_account_name(
    name: str,
    bank_name: str = "",
    category: str = "",
    iban: str = "",
) -> str:
    """Produce a clean human-readable account label without PII, IPs, or raw IBANs."""
    import re

    raw = str(name or "").strip()
    # Remove embedded phone numbers, emails, IPv4 addresses, and technical mode tags
    cleaned = re.sub(r"\([^)]*(?:\+\d|@|\d{1,3}\.\d{1,3}\.\d{1,3})[^)]*\)", "", raw)
    cleaned = re.sub(r"\s*\((?:live|paper|psd2)\)\s*", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\S+@\S+\.\S+", "", cleaned)
    cleaned = re.sub(r"\+\d[\d\s\-]{5,}", "", cleaned)
    cleaned = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "", cleaned)
    cleaned = re.sub(r"\btrading212\b", "Trading 212", cleaned, flags=re.I)
    cleaned = " ".join(cleaned.split()).strip(" -·")

    cat_labels = {
        "girokonto": "Girokonto",
        "tagesgeld": "Tagesgeld",
        "festgeld": "Festgeld",
        "verrechnungskonto": "Verrechnungskonto",
        "depot": "Depot",
    }
    cat_label = cat_labels.get(category.lower(), "Konto")
    clean_iban = re.sub(r"\s+", "", str(iban or "")).upper()
    is_raw_iban = bool(re.match(r"^[A-Z]{2}\d{12,}$", cleaned.replace(" ", "").upper()))
    is_placeholder = bool(re.match(r"^xxx-\d{3,4}$", cleaned, re.I))
    if not cleaned or is_raw_iban or is_placeholder:
        suffix = f" (•••{clean_iban[-4:]})" if len(clean_iban) >= 4 else ""
        prefix = f"{bank_name} " if bank_name else ""
        return f"{prefix}{cat_label}{suffix}".strip()
    if cleaned.lower() in ("checking account", "cash"):
        if bank_name and "trade republic" in bank_name.lower():
            return "Trade Republic Verrechnungskonto"
        return f"{bank_name} {cat_label}".strip() if bank_name else cat_label
    if cleaned.lower().endswith(" cash") and bank_name:
        cleaned = f"{cleaned[:-5].strip()} Verrechnungskonto"
    return cleaned


ISSUE_KEYS_TO_REDACT = frozenset(
    {
        "phone",
        "account",
        "iban",
        "username",
        "email",
        "owner_name",
        "applicant_name",
        "token",
        "secret",
        "password",
    }
)


def mask_sensitive_data(
    data: Any,
    *,
    extra_sensitive_keys: set[str] | frozenset[str] | None = None,
) -> Any:
    """Recursively scrub sensitive credentials (PIN, passwords, keys, sessions, IBANs) from data structures."""
    sensitive_keys = {
        CONF_PIN,
        "pin",
        "password",
        "passwd",
        "mariadb_password",
        "destatis_api_token",
        "token",
        "secret",
        "access_token",
        "refresh_token",
        "session_token",
        "tr_session_token",
        "tr_refresh_token",
        "tr_addon_token",
        "addon_token",
        "mcp_api_token",
        "phone",
        "phone_number",
        "tr_phone_number",
        "tr_device_id",
        "device_id",
        "api_key",
        "api_secret",
        "api_key_id",
        "api_secret_key",
        "key_id",
        "secret_key",
        "email",
        "ff_email",
        "ff_password",
        "ff_token",
        "ff_access_token",
        "ff_refresh_token",
        "wapi_token",
        "wapi_access_token",
        "passcode",
        "auth_code",
        "code",
        "private_key",
        "private_key_pem",
        "eb_private_key",
        "cookie",
        "authorization",
        "bearer",
        "session_id",
        "eb_session_id",
        "eb_app_id",
        "app_id",
        CONF_LOGIN,
        "login",
        "username",
        "user_id",
        "customer_id",
        "owner_name",
        "applicant_name",
        "purpose",
        *(ISSUE_KEYS_TO_REDACT - {"iban"}),
    }
    if extra_sensitive_keys:
        sensitive_keys.update(
            str(k).lower() for k in extra_sensitive_keys if str(k).lower() != "iban"
        )

    if isinstance(data, dict):
        masked_dict = {}
        for key, value in data.items():
            key_str = str(key)
            key_lower = key_str.lower()
            out_key = (
                mask_iban(key_str)
                if len(key_str) >= 15
                and key_str[:2].isalpha()
                and key_str[2:].isalnum()
                else key
            )
            if key_lower in sensitive_keys:
                masked_dict[out_key] = "***REDACTED***"
            elif key_lower in ("iban", "accountnumber", "account_number"):
                masked_dict[out_key] = mask_iban(str(value)) if value else value
            else:
                masked_dict[out_key] = mask_sensitive_data(
                    value, extra_sensitive_keys=extra_sensitive_keys
                )
        return masked_dict
    elif isinstance(data, list):
        return [
            mask_sensitive_data(item, extra_sensitive_keys=extra_sensitive_keys)
            for item in data
        ]
    elif isinstance(data, tuple):
        return tuple(
            mask_sensitive_data(item, extra_sensitive_keys=extra_sensitive_keys)
            for item in data
        )
    return data


def build_finance_hub_url(
    *,
    tab: str | None = None,
    config_entry_id: str | None = None,
    bank: str | None = None,
) -> str:
    """Build a Home Assistant deep link into the Finance & Banking Hub panel."""
    query: dict[str, str] = {}
    if tab:
        query["tab"] = tab
    if config_entry_id:
        query["config_entry"] = config_entry_id
    if bank:
        query["bank"] = bank
    if query:
        return f"homeassistant://navigate/finance-hub?{urlencode(query)}"
    return "homeassistant://navigate/finance-hub"


def get_bank_device_info(
    entry: ConfigEntry | None = None,
    version: str = "",
    *,
    bank_code: str | None = None,
    bank_name: str | None = None,
    **kwargs: Any,
) -> DeviceInfo:
    """Return DeviceInfo for the bank institution / gateway."""
    from .fints_banks import FINTS_BANK_PRESETS, resolve_bank_website_url

    conn_type = (entry.data if entry is not None else {}).get(
        "connection_type", "fints"
    )
    if conn_type == "enable_banking":
        aspsp = str(
            (entry.data if entry is not None else {}).get(
                "eb_aspsp_name", "Open Banking"
            )
        )
        config_url = (
            build_finance_hub_url(tab="settings", config_entry_id=entry.entry_id)
            if entry is not None
            else resolve_bank_website_url(aspsp_name=aspsp)
        )
        return DeviceInfo(
            identifiers={
                (DOMAIN, (entry.entry_id if entry is not None else bank_code or "hub"))
            },
            name=f"{aspsp} (PSD2)",
            manufacturer="Enable Banking (PSD2)",
            model="Open Banking Gateway",
            configuration_url=config_url,
        )
    bank_code = bank_code or str(
        (entry.data if entry is not None else {}).get(CONF_BANK_CODE, "Unknown")
    )
    bank_name = (
        bank_name
        or str((entry.data if entry is not None else {}).get("bank_name") or "")
    ).strip()
    if not bank_name and bank_code != "Unknown":
        for preset in FINTS_BANK_PRESETS:
            if preset.bank_code == bank_code:
                # Strip trailing "(BLZ)" from preset label for a clean device name
                bank_name = preset.label.split(" (", 1)[0].strip()
                break
    if bank_name:
        display_name = (
            f"{bank_name} (FinTS)"
            if entry is not None and conn_type == "fints"
            else bank_name
        )
    else:
        display_name = f"FinTS ({bank_code})"
    config_url = (
        build_finance_hub_url(tab="settings", config_entry_id=entry.entry_id)
        if entry is not None
        else resolve_bank_website_url(
            bank_code="" if bank_code == "Unknown" else bank_code,
            bank_name=bank_name,
        )
    )
    return DeviceInfo(
        identifiers={
            (DOMAIN, (entry.entry_id if entry is not None else bank_code or "hub"))
        },
        name=display_name,
        manufacturer=bank_name or "FinTS / HBCI",
        model="FinTS Banking Gateway",
        configuration_url=config_url,
    )


def get_bank_device_id(
    hass: HomeAssistant, entry: ConfigEntry, version: str = ""
) -> str:
    """Return the device registry ID of the parent FinTS bank gateway device."""
    bank_info = get_bank_device_info(entry, version)
    dev_reg = dr.async_get(hass)

    def _di_val(attr: str, default: Any = None) -> Any:
        if isinstance(bank_info, dict):
            val = bank_info.get(attr)
        else:
            val = getattr(bank_info, attr, None)
        return default if val is None else val

    config_url = _di_val("configuration_url")
    device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers=_di_val("identifiers", set()),
        name=_di_val("name"),
        manufacturer=_di_val("manufacturer"),
        model=_di_val("model"),
        configuration_url=config_url,
    )
    target_name = _di_val("name")
    if hasattr(dev_reg, "async_update_device") and (
        (config_url and getattr(device, "configuration_url", None) != config_url)
        or (target_name and getattr(device, "name", None) != target_name)
    ):
        dev_reg.async_update_device(
            device.id,
            **({"configuration_url": config_url} if config_url else {}),
            **({"name": target_name} if target_name else {}),
        )
    return device.id


def get_account_device_info(
    entry: ConfigEntry,
    iban: str,
    bic: str | None,
    bank_code: str | None,
    version: str = "",
    via_device_id: str | None = None,
) -> ChildDeviceInfo | DeviceInfo:
    """Return DeviceInfo or ChildDeviceInfo for a specific bank account."""
    bank_label = (
        sanitize_connection_title(str(getattr(entry, "title", "") or ""))
        if entry is not None
        else ""
    )
    clean_name = sanitize_account_name("", bank_name=bank_label, iban=iban)
    if via_device_id is not None:
        return ChildDeviceInfo(
            identifiers={
                (
                    DOMAIN,
                    f"{(entry.entry_id if entry is not None else bank_code or 'hub')}_{iban}",
                )
            },
            name=clean_name,
            parent_device_id=via_device_id,
        )
    manufacturer = bic or f"BLZ {bank_code}" if bank_code else "FinTS Banking"
    return DeviceInfo(
        identifiers={
            (
                DOMAIN,
                f"{(entry.entry_id if entry is not None else bank_code or 'hub')}_{iban}",
            )
        },
        name=clean_name,
        manufacturer=manufacturer,
        model="Bank Account",
        configuration_url=build_finance_hub_url(tab="banking", bank=bank_label or None),
    )


def normalize_fints_tx(tx: Any, default_currency: str = "EUR") -> dict[str, Any]:
    """Normalize a python-fints transaction object into a serializable dictionary."""
    data = (
        getattr(tx, "data", {})
        if hasattr(tx, "data")
        else (tx if isinstance(tx, dict) else {})
    )
    tx_amt = 0.0
    tx_curr = default_currency
    amt_obj = data.get("amount")
    if amt_obj is not None:
        if hasattr(amt_obj, "amount"):
            tx_amt = float(amt_obj.amount)
            tx_curr = getattr(amt_obj, "currency", default_currency) or default_currency
        elif isinstance(amt_obj, (int, float)):
            tx_amt = float(amt_obj)
    return {
        "amount": tx_amt,
        "currency": tx_curr,
        "date": str(data.get("date") or data.get("entry_date") or ""),
        "purpose": str(data.get("purpose") or data.get("remittance_information") or ""),
        "applicant_name": str(data.get("applicant_name") or data.get("name") or ""),
    }


def fetch_fints_bank_extras(client: Any) -> dict[str, Any]:
    """Safely fetch optional bank info, communication endpoints, statements, and status protocol."""
    extras: dict[str, Any] = {
        "bank_info": None,
        "communication_endpoints": [],
        "statements_count": 0,
        "latest_statement_date": None,
        "statements": [],
        "status_protocol": [],
    }
    try:
        info = client.get_information()
        if isinstance(info, dict):
            bpd = info.get("bank") or {}
            extras["bank_info"] = {
                "name": str(bpd.get("name") or ""),
                "supported_operations": len(bpd.get("supported_operations") or {}),
            }
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Could not fetch FinTS bank info: %s", err)
    try:
        eps = client.get_communication_endpoints()
        if isinstance(eps, list):
            extras["communication_endpoints"] = [str(e) for e in eps[:10]]
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Could not fetch FinTS communication endpoints: %s", err)
    try:
        stmts = client.get_statements()
        if isinstance(stmts, list):
            extras["statements_count"] = len(stmts)
            dates = [
                str(getattr(s, "date", "") or "")
                for s in stmts
                if getattr(s, "date", None)
            ]
            if dates:
                extras["latest_statement_date"] = max(dates)
            extras["statements"] = [
                {
                    "number": str(getattr(s, "statement_number", "")),
                    "date": str(getattr(s, "date", "")),
                }
                for s in stmts[:10]
            ]
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Could not fetch FinTS statements: %s", err)
    try:
        proto = client.get_status_protocol()
        if isinstance(proto, list):
            extras["status_protocol"] = [str(p) for p in proto[:10]]
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Could not fetch FinTS status protocol: %s", err)
    return extras
