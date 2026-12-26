"""Repair flows for the FinTS & Open Banking (PSD2) integration."""

from __future__ import annotations

import hmac
import logging
import secrets
from typing import Any
from urllib.parse import parse_qs, urlparse

import voluptuous as vol
from homeassistant import data_entry_flow
from homeassistant.components.repairs import RepairsFlow
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import FinTSClient
from .const import (
    CONF_BANK_CODE,
    CONF_CONNECTION_TYPE,
    CONF_CUSTOMER_ID,
    CONF_EB_APP_ID,
    CONF_EB_ASPSP_NAME,
    CONF_EB_COUNTRY,
    CONF_EB_PRIVATE_KEY,
    CONF_EB_REDIRECT_URL,
    CONF_EB_SESSION_ID,
    CONF_EB_VALID_UNTIL,
    CONF_LOGIN,
    CONF_PIN,
    CONF_PRODUCT_ID,
    CONF_SERVER,
    CONF_TAN_MEDIUM,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_PRODUCT_ID,
    DOMAIN,
)
from .enable_banking import EnableBankingClient
from .enable_banking_flow import DEFAULT_EB_REDIRECT_URL

_LOGGER = logging.getLogger(__name__)


def _extract_code_and_state(raw: str) -> tuple[str, str | None]:
    """Extract OAuth authorization code and optional state from a callback URL or raw code string."""
    cleaned = raw.strip()
    if "code=" in cleaned:
        parsed = urlparse(cleaned)
        qs = parse_qs(parsed.query)
        code = str(qs["code"][0]).strip() if qs.get("code") else cleaned
        state = str(qs["state"][0]).strip() if qs.get("state") else None
        return code, state
    return cleaned, None


class FinTSRepairFlow(RepairsFlow):
    """Repair flow to renew FinTS credentials or Enable Banking PSD2 consent."""

    def __init__(self, issue_id: str, entry_id: str) -> None:
        """Initialize the repair flow."""
        super().__init__()
        self._issue_id = issue_id
        self._entry_id = entry_id
        self._auth_url: str = ""
        self._oauth_state: str = ""
        self._eb_client: EnableBankingClient | None = None

    def _get_entry(self) -> ConfigEntry | None:
        return self.hass.config_entries.async_get_entry(self._entry_id)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Route to FinTS or Enable Banking repair step."""
        entry = self._get_entry()
        if entry is None:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
            return self.async_abort(reason="entry_not_found")

        ctype = entry.data.get(CONF_CONNECTION_TYPE)
        if ctype == CONNECTION_TYPE_ENABLE_BANKING:
            return await self.async_step_renew_psd2(user_input)
        if ctype == CONNECTION_TYPE_TR_NATIVE:
            return await self.async_step_renew_traderepublic(user_input)
        return await self.async_step_renew_fints(user_input)

    async def async_step_renew_traderepublic(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Trigger Trade Republic native re-authentication directly from Repairs."""
        entry = self._get_entry()
        if entry is None:
            return self.async_abort(reason="entry_not_found")
        if user_input is not None:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
            entry.async_start_reauth(self.hass)
            return self.async_create_entry(title="", data={})
        return self.async_show_form(
            step_id="renew_traderepublic",
            data_schema=vol.Schema({}),
            description_placeholders={"bank": str(entry.title or "Trade Republic")},
        )

    async def async_step_renew_psd2(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Renew Enable Banking PSD2 OAuth2 consent directly in the repair flow."""
        entry = self._get_entry()
        if entry is None:
            return self.async_abort(reason="entry_not_found")

        errors: dict[str, str] = {}
        if self._eb_client is None:
            self._eb_client = EnableBankingClient(
                hass=self.hass,
                app_id=str(entry.data.get(CONF_EB_APP_ID, "")),
                private_key_pem=str(entry.data.get(CONF_EB_PRIVATE_KEY, "")),
                aspsp_name=str(entry.data.get(CONF_EB_ASPSP_NAME, "")),
                country=str(entry.data.get(CONF_EB_COUNTRY, "DE")),
            )

        if user_input is not None:
            code, returned_state = _extract_code_and_state(
                str(user_input.get("eb_code") or "")
            )
            if not code:
                errors["eb_code"] = "missing_auth_code"
            elif (
                returned_state is not None
                and self._oauth_state
                and not hmac.compare_digest(returned_state, self._oauth_state)
            ):
                errors["base"] = "invalid_auth"
            else:
                try:
                    sess = await self._eb_client.async_create_session(code)
                    new_data = dict(entry.data)
                    new_data[CONF_EB_SESSION_ID] = sess["session_id"]
                    access = sess.get("access") or {}
                    if isinstance(access, dict) and access.get("valid_until"):
                        new_data[CONF_EB_VALID_UNTIL] = str(access["valid_until"])
                    self.hass.config_entries.async_update_entry(entry, data=new_data)
                    ir.async_delete_issue(
                        self.hass, DOMAIN, f"auth_renewal_required_{entry.entry_id}"
                    )
                    ir.async_delete_issue(
                        self.hass, DOMAIN, f"psd2_consent_expiring_{entry.entry_id}"
                    )
                    await self.hass.config_entries.async_reload(entry.entry_id)
                    return self.async_create_entry(title="", data={})
                except Exception as err:
                    _LOGGER.warning("PSD2 repair renewal failed: %s", err)
                    errors["base"] = "cannot_connect"

        if not self._auth_url:
            try:
                redirect_url = str(
                    entry.data.get(CONF_EB_REDIRECT_URL) or DEFAULT_EB_REDIRECT_URL
                )
                self._oauth_state = secrets.token_urlsafe(24)
                self._auth_url = await self._eb_client.async_start_auth(
                    redirect_url=redirect_url,
                    state=self._oauth_state,
                    valid_days=180,
                )
            except Exception as err:
                _LOGGER.warning("Failed to create PSD2 repair auth link: %s", err)
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="renew_psd2",
            data_schema=vol.Schema(
                {
                    vol.Required("eb_code"): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.TEXT)
                    ),
                }
            ),
            errors=errors,
            description_placeholders={
                "bank": str(entry.data.get(CONF_EB_ASPSP_NAME) or entry.title),
                "auth_url": self._auth_url or "https://enablebanking.com/",
            },
        )

    async def async_step_renew_fints(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Update FinTS PIN / TAN medium directly in the repair flow."""
        entry = self._get_entry()
        if entry is None:
            return self.async_abort(reason="entry_not_found")

        errors: dict[str, str] = {}
        if user_input is not None:
            new_pin = str(user_input.get(CONF_PIN) or entry.data.get(CONF_PIN, ""))
            new_tan = str(
                user_input.get(CONF_TAN_MEDIUM) or entry.data.get(CONF_TAN_MEDIUM, "")
            )
            client = FinTSClient(
                hass=self.hass,
                bank_code=entry.data[CONF_BANK_CODE],
                login=entry.data[CONF_LOGIN],
                pin=new_pin,
                server=entry.data[CONF_SERVER],
                customer_id=entry.data.get(CONF_CUSTOMER_ID),
                product_id=entry.options.get(
                    CONF_PRODUCT_ID,
                    entry.data.get(CONF_PRODUCT_ID, DEFAULT_PRODUCT_ID),
                ),
                tan_medium=new_tan or None,
            )
            try:
                await client.async_fetch_all_data()
            except Exception as err:
                _LOGGER.warning("FinTS repair verification failed: %s", err)
                errors["base"] = "invalid_auth"
            else:
                new_data = dict(entry.data)
                new_data[CONF_PIN] = new_pin
                if new_tan:
                    new_data[CONF_TAN_MEDIUM] = new_tan
                self.hass.config_entries.async_update_entry(entry, data=new_data)
                ir.async_delete_issue(
                    self.hass, DOMAIN, f"auth_renewal_required_{entry.entry_id}"
                )
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="renew_fints",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_PIN, default=""): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Optional(
                        CONF_TAN_MEDIUM,
                        default=str(entry.data.get(CONF_TAN_MEDIUM, "")),
                    ): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
                }
            ),
            errors=errors,
            description_placeholders={
                "bank": str(entry.title or entry.data.get(CONF_BANK_CODE, "Bank")),
            },
        )


class LegacyMigratedRepairFlow(RepairsFlow):
    """Repair flow to confirm legacy migration and clean up disabled legacy entry."""

    def __init__(
        self,
        issue_id: str,
        legacy_entry_id: str,
        legacy_domain: str,
        source: str,
    ) -> None:
        """Initialize the legacy migration cleanup flow."""
        super().__init__()
        self._issue_id = issue_id
        self._legacy_entry_id = legacy_entry_id
        self._legacy_domain = legacy_domain
        self._source = source

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Forward to confirmation step."""
        return await self.async_step_confirm(user_input)

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Dismiss the migration notice and remove the disabled legacy config entry."""
        if user_input is not None:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
            if self._legacy_entry_id:
                old_entry = self.hass.config_entries.async_get_entry(
                    self._legacy_entry_id
                )
                if old_entry is not None and old_entry.disabled_by is not None:
                    await self.hass.config_entries.async_remove(self._legacy_entry_id)
            return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders={
                "source": self._source,
                "legacy_domain": self._legacy_domain,
                "entry_id": self._legacy_entry_id,
            },
        )


class ConfirmRepairFlow(RepairsFlow):
    """Confirm restarting Home Assistant after an integration update."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        return await self.async_step_confirm(user_input)

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> Any:
        if user_input is not None:
            await self.hass.services.async_call("homeassistant", "restart")
            return self.async_create_entry(title="", data={})
        return self.async_show_form(step_id="confirm")


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, Any] | None,
) -> RepairsFlow:
    """Create a repair fix flow for FinTS / Enable Banking / migration issues."""
    if issue_id.startswith("restart_required_"):
        return ConfirmRepairFlow()
    if issue_id.startswith("migrated_"):
        legacy_entry_id = str((data or {}).get("entry_id") or "")
        if not legacy_entry_id and "_" in issue_id:
            legacy_entry_id = issue_id.split("_")[-1]
        legacy_domain = str((data or {}).get("legacy_domain") or "")
        if not legacy_domain and "_" in issue_id:
            parts = issue_id.removeprefix("migrated_").rsplit("_", 1)
            if parts:
                legacy_domain = parts[0]
        old_entry = (
            hass.config_entries.async_get_entry(legacy_entry_id)
            if legacy_entry_id
            else None
        )
        source = str(
            (data or {}).get("source")
            or (old_entry.title if old_entry is not None else "")
            or legacy_entry_id
            or "Legacy integration"
        )
        return LegacyMigratedRepairFlow(
            issue_id=issue_id,
            legacy_entry_id=legacy_entry_id,
            legacy_domain=legacy_domain
            or (old_entry.domain if old_entry else "legacy"),
            source=source,
        )

    entry_id = str((data or {}).get("entry_id") or "")
    if not entry_id:
        for prefix in ("auth_renewal_required_", "psd2_consent_expiring_"):
            if issue_id.startswith(prefix):
                entry_id = issue_id.removeprefix(prefix)
                break
    return FinTSRepairFlow(issue_id=issue_id, entry_id=entry_id)
