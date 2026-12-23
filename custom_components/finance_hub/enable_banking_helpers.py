"""Helper functions and schema builders for Enable Banking PSD2 flow."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import voluptuous as vol
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from homeassistant.helpers.selector import (
    FileSelector,
    FileSelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_EB_APP_ID,
    CONF_EB_ASPSP_NAME,
    CONF_EB_COUNTRY,
    CONF_EB_PRIVATE_KEY,
    CONF_EB_REDIRECT_URL,
)

DEFAULT_EB_REDIRECT_URL = "https://enablebanking.com/"
_UUID_RE = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.IGNORECASE,
)


def _is_safe_redirect_url(url: str) -> bool:
    """Allow https:// redirect URLs or local http://localhost / 127.0.0.1 callbacks."""
    parsed = urlparse(url.strip())
    if parsed.scheme == "https" and bool(parsed.netloc):
        return True
    if parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
        return True
    return False


def _extract_auth_code_and_state(raw_input: str) -> tuple[str, str | None]:
    """Extract OAuth authorization code and optional state from raw code or callback URL."""
    val = raw_input.strip()
    if "code=" in val:
        parsed = urlparse(val)
        qs = parse_qs(parsed.query)
        code = qs["code"][0] if qs.get("code") else val
        state = qs["state"][0] if qs.get("state") else None
        return code, state
    return val, None


def _extract_auth_code(raw_input: str) -> str:
    """Extract OAuth authorization code from raw code or full callback URL."""
    code, _ = _extract_auth_code_and_state(raw_input)
    return code


def _extract_app_id_from_filename(filename: str) -> str:
    """Extract Enable Banking UUID Application ID from an uploaded `<uuid>.pem` filename."""
    match = _UUID_RE.search(filename or "")
    return match.group(1) if match else ""


def _validate_pem_private_key(pem_text: str) -> bool:
    """Return True if pem_text is a valid unencrypted RSA/EC PEM private key."""
    try:
        load_pem_private_key(pem_text.strip().encode("utf-8"), password=None)
        return True
    except (ValueError, TypeError):
        return False


def build_eb_credentials_schema(
    app_id: str,
    country: str,
    redirect_url: str,
    has_existing: bool = False,
) -> vol.Schema:
    """Build Enable Banking credentials upload schema."""
    fields: dict[Any, Any] = {}
    if has_existing:
        fields[vol.Optional("reuse_existing_key", default=True)] = bool
    fields.update(
        {
            vol.Optional("eb_key_file"): FileSelector(
                FileSelectorConfig(accept=".pem,.key,application/x-pem-file")
            ),
            vol.Optional(CONF_EB_APP_ID, default=app_id): str,
            vol.Optional(CONF_EB_PRIVATE_KEY): TextSelector(
                TextSelectorConfig(multiline=True, type=TextSelectorType.TEXT)
            ),
            vol.Optional(CONF_EB_COUNTRY, default=country): str,
            vol.Optional(CONF_EB_REDIRECT_URL, default=redirect_url): str,
        }
    )
    return vol.Schema(fields)


def build_aspsp_select_schema(
    aspsps: list[dict[str, Any]],
    eb_data: dict[str, Any],
    preset_bank: str,
) -> vol.Schema:
    """Build sorted PSD2 ASPSP bank selection schema."""
    from .fints_banks import PSD2_ASPSP_NAMES

    by_name: dict[str, str] = {}
    name_counts: dict[str, int] = {}
    for a in aspsps:
        n = str(a.get("name") or "").strip()
        if n:
            name_counts[n] = name_counts.get(n, 0) + 1
    for a in aspsps:
        name = str(a.get("name") or "").strip()
        if not name:
            continue
        cc = str(a.get("country") or eb_data.get(CONF_EB_COUNTRY) or "").upper()
        bic = str(a.get("bic") or "")
        key = f"{name} ({cc})" if name_counts.get(name, 0) > 1 and cc else name
        parts = [p for p in (cc, bic) if p]
        by_name[key] = f"{name} ({' · '.join(parts)})" if parts else name

    if not by_name:
        for preset_name in PSD2_ASPSP_NAMES.values():
            if preset_name:
                by_name[preset_name] = preset_name

    options = [
        SelectOptionDict(value=k, label=by_name[k])
        for k in sorted(by_name, key=lambda s: by_name[s].lower())
    ]
    target_name = str(eb_data.get(CONF_EB_ASPSP_NAME) or preset_bank or "").lower()
    selected_default = next(
        (k for k in options if target_name and target_name in k["value"].lower()),
        None,
    )
    field_key = (
        vol.Required(CONF_EB_ASPSP_NAME, default=selected_default["value"])
        if selected_default is not None
        else vol.Required(CONF_EB_ASPSP_NAME)
    )
    return vol.Schema(
        {
            field_key: SelectSelector(
                SelectSelectorConfig(
                    options=options,
                    mode=SelectSelectorMode.DROPDOWN,
                    custom_value=True,
                )
            ),
            vol.Optional("eb_psu_type", default="personal"): SelectSelector(
                SelectSelectorConfig(
                    options=[
                        SelectOptionDict(value="personal", label="Personal Account"),
                        SelectOptionDict(value="business", label="Business Account"),
                    ],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )
