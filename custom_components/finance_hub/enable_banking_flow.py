"""Enable Banking (PSD2 / Open Banking) config flow steps."""

from __future__ import annotations

import hmac
import logging
import re
import secrets
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

import voluptuous as vol
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from homeassistant import config_entries
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.exceptions import ConfigEntryAuthFailed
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
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_EB_APP_ID,
    CONF_EB_ASPSP_NAME,
    CONF_EB_COUNTRY,
    CONF_EB_PRIVATE_KEY,
    CONF_EB_REDIRECT_URL,
    CONF_EB_SESSION_ID,
    CONF_EB_VALID_UNTIL,
    CONNECTION_TYPE_ENABLE_BANKING,
    DOMAIN,
)
from .enable_banking import EnableBankingClient

_LOGGER = logging.getLogger(__name__)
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


class EnableBankingFlowMixin(config_entries.ConfigFlow if TYPE_CHECKING else object):
    """Mixin providing Enable Banking PSD2 OAuth steps for FinTSConfigFlow."""

    hass: Any
    _reauth_entry: config_entries.ConfigEntry | None
    _eb_preset_bank: str
    _eb_preset_country: str
    _eb_data: dict[str, Any]
    _eb_aspsps: list[dict[str, Any]]
    _eb_auth_url: str

    def _existing_eb_entry(self) -> config_entries.ConfigEntry | None:
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_ENABLE_BANKING:
                return entry
        return None

    async def async_step_eb_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Collect Enable Banking `.pem` file (or PEM text) & auto-fill Application ID."""
        errors: dict[str, str] = {}
        existing = self._existing_eb_entry()

        if user_input is not None:
            app_id = str(user_input.get(CONF_EB_APP_ID) or "").strip()
            priv_key = str(user_input.get(CONF_EB_PRIVATE_KEY) or "").strip()
            uploaded_id = user_input.get("eb_key_file")

            if uploaded_id:
                with process_uploaded_file(self.hass, str(uploaded_id)) as fpath:
                    raw_pem = await self.hass.async_add_executor_job(
                        fpath.read_text, "utf-8"
                    )
                    priv_key = str(raw_pem).strip()
                    if not app_id:
                        app_id = _extract_app_id_from_filename(fpath.name)
            elif (
                not priv_key
                and existing is not None
                and user_input.get("reuse_existing_key", True)
            ):
                # Reuse stored private key without ever sending it back to the browser
                priv_key = str(existing.data.get(CONF_EB_PRIVATE_KEY) or "")

            country = str(user_input.get(CONF_EB_COUNTRY, "DE")).strip().upper()
            redirect_url = str(
                user_input.get(CONF_EB_REDIRECT_URL) or DEFAULT_EB_REDIRECT_URL
            ).strip()

            if not priv_key or not _validate_pem_private_key(priv_key):
                errors["base"] = "invalid_key"
            elif not app_id:
                errors["base"] = "missing_app_id"
            elif not _is_safe_redirect_url(redirect_url):
                errors["base"] = "invalid_redirect_url"
            else:
                probe = EnableBankingClient(
                    hass=self.hass,
                    app_id=app_id,
                    private_key_pem=priv_key,
                    aspsp_name="",
                    country=country,
                )
                try:
                    aspsps = await probe.async_get_aspsps(country)
                except ConfigEntryAuthFailed as err:
                    _LOGGER.warning(
                        "Enable Banking auth failed for country %s: %s", country, err
                    )
                    errors["base"] = "invalid_auth"
                except UpdateFailed as err:
                    _LOGGER.warning(
                        "Enable Banking ASPSP discovery failed for country %s: %s",
                        country,
                        err,
                    )
                    errors["base"] = "cannot_connect"
                except Exception:
                    _LOGGER.exception("Enable Banking ASPSP discovery failed")
                    errors["base"] = "unknown"
                else:
                    if any("mock" in str(a.get("name", "")).lower() for a in aspsps):
                        _LOGGER.warning(
                            "Enable Banking key appears to be a Sandbox app (found Mock ASPSP in %d entries)",
                            len(aspsps),
                        )
                        errors["base"] = "sandbox_no_bank"
                        return self.async_show_form(
                            step_id="eb_credentials",
                            data_schema=self._eb_credentials_schema(
                                app_id, country, redirect_url
                            ),
                            errors=errors,
                            description_placeholders={
                                "cp_url": "https://enablebanking.com/cp/applications",
                                "guide_url": "https://github.com/FaserF/ha-finance-hub#-open-banking-psd2--enable-banking-setup",
                            },
                        )
                    self._eb_data = {
                        CONF_CONNECTION_TYPE: CONNECTION_TYPE_ENABLE_BANKING,
                        CONF_EB_APP_ID: app_id,
                        CONF_EB_PRIVATE_KEY: priv_key,
                        CONF_EB_COUNTRY: country,
                        CONF_EB_REDIRECT_URL: redirect_url,
                    }
                    self._eb_aspsps = aspsps
                    preset_bank = getattr(self, "_eb_preset_bank", "")
                    if preset_bank:
                        match = next(
                            (
                                a
                                for a in aspsps
                                if preset_bank.lower() in str(a.get("name", "")).lower()
                            ),
                            None,
                        )
                        match_country = country
                        if match is None:
                            # Universal fallback: query all European ASPSPs in one call
                            all_aspsps: list[dict[str, Any]] = []
                            try:
                                all_aspsps = await probe.async_get_aspsps(None)
                            except (ConfigEntryAuthFailed, UpdateFailed) as err:
                                _LOGGER.debug(
                                    "Global Enable Banking /aspsps fallback failed: %s",
                                    err,
                                )
                            if all_aspsps:
                                q_low = preset_bank.lower()
                                exact = [
                                    a
                                    for a in all_aspsps
                                    if str(a.get("name", "")).lower() == q_low
                                ]
                                partial = [
                                    a
                                    for a in all_aspsps
                                    if q_low in str(a.get("name", "")).lower()
                                ]
                                candidates = exact or partial
                                if candidates:
                                    pref_order = (
                                        country,
                                        "DE",
                                        "AT",
                                        "LU",
                                        "SE",
                                        "LT",
                                        "IE",
                                        "NL",
                                        "BE",
                                        "FR",
                                        "FI",
                                        "GB",
                                    )
                                    candidates.sort(
                                        key=lambda a: (
                                            pref_order.index(c)
                                            if (
                                                c := str(a.get("country") or "").upper()
                                            )
                                            in pref_order
                                            else len(pref_order)
                                        )
                                    )
                                    match = candidates[0]
                                    match_country = str(
                                        match.get("country") or country
                                    ).upper()
                                    self._eb_aspsps = all_aspsps
                        if match is not None:
                            _LOGGER.info(
                                "Matched Enable Banking ASPSP preset '%s' -> '%s' (%s)",
                                preset_bank,
                                match["name"],
                                match_country,
                            )
                            self._eb_data[CONF_EB_ASPSP_NAME] = str(match["name"])
                            self._eb_data[CONF_EB_COUNTRY] = match_country
                            self._eb_data["eb_psu_type"] = "personal"
                            return await self._async_prepare_eb_auth(errors)
                        if match is None and any(
                            "mock" in str(a.get("name", "")).lower()
                            for a in self._eb_aspsps
                        ):
                            _LOGGER.warning(
                                "Enable Banking app appears to be in Sandbox mode (found Mock ASPSP, %d entries). "
                                "Create/switch to a Production app in Enable Banking Control Panel for '%s'.",
                                len(self._eb_aspsps),
                                preset_bank,
                            )
                            errors["base"] = "sandbox_no_bank"
                        _LOGGER.warning(
                            "No Enable Banking ASPSP match found for '%s' in %s or global list (%d entries)",
                            preset_bank,
                            country,
                            len(self._eb_aspsps),
                        )
                    return await self.async_step_eb_select_bank()

        default_app_id = existing.data.get(CONF_EB_APP_ID, "") if existing else ""
        default_country = getattr(self, "_eb_preset_country", "") or (
            existing.data.get(CONF_EB_COUNTRY, "DE") if existing else "DE"
        )
        default_redirect = (
            existing.data.get(CONF_EB_REDIRECT_URL, DEFAULT_EB_REDIRECT_URL)
            if existing
            else DEFAULT_EB_REDIRECT_URL
        )

        return self.async_show_form(
            step_id="eb_credentials",
            data_schema=self._eb_credentials_schema(
                default_app_id,
                default_country,
                default_redirect,
                has_existing=existing is not None,
            ),
            errors=errors,
            description_placeholders={
                "cp_url": "https://enablebanking.com/cp/applications",
                "guide_url": "https://github.com/FaserF/ha-finance-hub#-open-banking-psd2--enable-banking-setup",
            },
        )

    def _eb_credentials_schema(
        self,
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

    async def async_step_eb_select_bank(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Pick an ASPSP bank and account type (personal/business)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_choice = str(user_input[CONF_EB_ASPSP_NAME]).strip()
            if "::" in raw_choice:
                name_part, country_part = raw_choice.rsplit("::", 1)
                self._eb_data[CONF_EB_ASPSP_NAME] = name_part.strip()
                self._eb_data[CONF_EB_COUNTRY] = country_part.strip().upper()
            elif (
                raw_choice.endswith(")")
                and " (" in raw_choice
                and len(raw_choice.rsplit(" (", 1)[1][:-1]) == 2
            ):
                name_part, country_part = raw_choice.rsplit(" (", 1)
                self._eb_data[CONF_EB_ASPSP_NAME] = name_part.strip()
                self._eb_data[CONF_EB_COUNTRY] = country_part[:-1].strip().upper()
            else:
                self._eb_data[CONF_EB_ASPSP_NAME] = raw_choice
            self._eb_data["eb_psu_type"] = str(
                user_input.get("eb_psu_type") or "personal"
            )
            return await self._async_prepare_eb_auth(errors)

        from .fints_banks import PSD2_ASPSP_NAMES

        by_name: dict[str, str] = {}
        name_counts: dict[str, int] = {}
        for a in self._eb_aspsps:
            n = str(a.get("name") or "").strip()
            if n:
                name_counts[n] = name_counts.get(n, 0) + 1
        for a in self._eb_aspsps:
            name = str(a.get("name") or "").strip()
            if not name:
                continue
            cc = str(
                a.get("country") or self._eb_data.get(CONF_EB_COUNTRY) or ""
            ).upper()
            bic = str(a.get("bic") or "")
            key = f"{name} ({cc})" if name_counts.get(name, 0) > 1 and cc else name
            parts = [p for p in (cc, bic) if p]
            by_name[key] = f"{name} ({' · '.join(parts)})" if parts else name

        # Only add preset fallback if the live API returned zero entries
        if not by_name:
            for preset_name in PSD2_ASPSP_NAMES.values():
                if preset_name:
                    by_name[preset_name] = preset_name

        options = [
            SelectOptionDict(value=k, label=by_name[k])
            for k in sorted(by_name, key=lambda s: by_name[s].lower())
        ]
        target_name = str(
            self._eb_data.get(CONF_EB_ASPSP_NAME)
            or getattr(self, "_eb_preset_bank", "")
            or ""
        ).lower()
        selected_default = next(
            (k for k in options if target_name and target_name in k["value"].lower()),
            None,
        )
        field_key = (
            vol.Required(CONF_EB_ASPSP_NAME, default=selected_default["value"])
            if selected_default is not None
            else vol.Required(CONF_EB_ASPSP_NAME)
        )
        schema = vol.Schema(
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
                            SelectOptionDict(
                                value="personal", label="Personal Account"
                            ),
                            SelectOptionDict(
                                value="business", label="Business Account"
                            ),
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="eb_select_bank", data_schema=schema, errors=errors
        )

    async def _async_prepare_eb_auth(
        self, errors: dict[str, str]
    ) -> config_entries.ConfigFlowResult:
        client = EnableBankingClient(
            hass=self.hass,
            app_id=self._eb_data[CONF_EB_APP_ID],
            private_key_pem=self._eb_data[CONF_EB_PRIVATE_KEY],
            aspsp_name=self._eb_data[CONF_EB_ASPSP_NAME],
            country=self._eb_data[CONF_EB_COUNTRY],
        )
        try:
            self._eb_oauth_state = secrets.token_urlsafe(24)
            self._eb_auth_url = await client.async_start_auth(
                redirect_url=self._eb_data[CONF_EB_REDIRECT_URL],
                state=self._eb_oauth_state,
                psu_type=self._eb_data.get("eb_psu_type", "personal"),
            )
        except ConfigEntryAuthFailed as err:
            _LOGGER.warning(
                "Enable Banking /auth rejected for %s (%s): %s",
                self._eb_data.get(CONF_EB_ASPSP_NAME),
                self._eb_data.get(CONF_EB_COUNTRY),
                err,
            )
            errors["base"] = "invalid_auth"
            return await self.async_step_eb_select_bank_form(errors)
        except UpdateFailed as err:
            _LOGGER.warning(
                "Enable Banking /auth failed for %s (%s): %s",
                self._eb_data.get(CONF_EB_ASPSP_NAME),
                self._eb_data.get(CONF_EB_COUNTRY),
                err,
            )
            errors["base"] = "cannot_connect"
            return await self.async_step_eb_select_bank_form(errors)
        return await self.async_step_eb_authorize()

    async def async_step_eb_select_bank_form(
        self, errors: dict[str, str]
    ) -> config_entries.ConfigFlowResult:
        """Render the sorted PSD2 bank selector form with error feedback."""
        from .fints_banks import PSD2_ASPSP_NAMES

        by_name: dict[str, str] = {}
        name_counts: dict[str, int] = {}
        for a in self._eb_aspsps:
            n = str(a.get("name") or "").strip()
            if n:
                name_counts[n] = name_counts.get(n, 0) + 1
        for a in self._eb_aspsps:
            name = str(a.get("name") or "").strip()
            if not name:
                continue
            cc = str(
                a.get("country") or self._eb_data.get(CONF_EB_COUNTRY) or ""
            ).upper()
            bic = str(a.get("bic") or "")
            key = f"{name} ({cc})" if name_counts.get(name, 0) > 1 and cc else name
            parts = [p for p in (cc, bic) if p]
            by_name[key] = f"{name} ({' · '.join(parts)})" if parts else name

        # Only add preset fallback if the live API returned zero entries
        if not by_name:
            for preset_name in PSD2_ASPSP_NAMES.values():
                if preset_name:
                    by_name[preset_name] = preset_name

        options = [
            SelectOptionDict(value=k, label=by_name[k])
            for k in sorted(by_name, key=lambda s: by_name[s].lower())
        ]
        target_name = str(
            self._eb_data.get(CONF_EB_ASPSP_NAME)
            or getattr(self, "_eb_preset_bank", "")
            or ""
        ).lower()
        selected_default = next(
            (k for k in options if target_name and target_name in k["value"].lower()),
            None,
        )
        field_key = (
            vol.Required(CONF_EB_ASPSP_NAME, default=selected_default["value"])
            if selected_default is not None
            else vol.Required(CONF_EB_ASPSP_NAME)
        )
        schema = vol.Schema(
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
                            SelectOptionDict(
                                value="personal", label="Personal Account"
                            ),
                            SelectOptionDict(
                                value="business", label="Business Account"
                            ),
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="eb_select_bank", data_schema=schema, errors=errors
        )

    async def async_step_eb_authorize(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Display bank OAuth consent URL and exchange returned code for session_id."""
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_code = str(user_input.get("auth_code") or "").strip()
            if not raw_code:
                return await self._async_prepare_eb_auth(errors)
            code, returned_state = _extract_auth_code_and_state(raw_code)
            expected_state = getattr(self, "_eb_oauth_state", "")
            if (
                returned_state is not None
                and expected_state
                and not hmac.compare_digest(returned_state, expected_state)
            ):
                errors["base"] = "invalid_auth"
                return self.async_show_form(
                    step_id="eb_authorize",
                    data_schema=vol.Schema(
                        {vol.Optional("auth_code", default=""): str}
                    ),
                    errors=errors,
                    description_placeholders={
                        "auth_url": getattr(self, "_eb_auth_url", ""),
                        "aspsp": self._eb_data.get(CONF_EB_ASPSP_NAME, ""),
                    },
                )
            client = EnableBankingClient(
                hass=self.hass,
                app_id=self._eb_data[CONF_EB_APP_ID],
                private_key_pem=self._eb_data[CONF_EB_PRIVATE_KEY],
                aspsp_name=self._eb_data[CONF_EB_ASPSP_NAME],
                country=self._eb_data[CONF_EB_COUNTRY],
            )
            try:
                sess = await client.async_create_session(code)
            except ConfigEntryAuthFailed:
                errors["base"] = "invalid_auth"
            except UpdateFailed:
                errors["base"] = "cannot_connect"
            else:
                data = {
                    **self._eb_data,
                    CONF_EB_SESSION_ID: str(sess["session_id"]),
                    CONF_EB_VALID_UNTIL: client.valid_until,
                }
                if self._reauth_entry is not None:
                    self.hass.config_entries.async_update_entry(
                        self._reauth_entry, data=data
                    )
                    await self.hass.config_entries.async_reload(
                        self._reauth_entry.entry_id
                    )
                    return self.async_abort(reason="reauth_successful")

                uid = f"eb_{data[CONF_EB_COUNTRY]}_{data[CONF_EB_ASPSP_NAME]}_{data[CONF_EB_APP_ID][:8]}"
                await self.async_set_unique_id(uid)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"{data[CONF_EB_ASPSP_NAME]} (PSD2)",
                    data=data,
                )

        return self.async_show_form(
            step_id="eb_authorize",
            data_schema=vol.Schema({vol.Optional("auth_code", default=""): str}),
            errors=errors,
            description_placeholders={
                "auth_url": getattr(self, "_eb_auth_url", ""),
                "aspsp": self._eb_data.get(CONF_EB_ASPSP_NAME, ""),
            },
        )
