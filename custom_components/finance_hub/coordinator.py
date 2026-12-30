"""Data update coordinator for the FinTS Banking integration."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import FinTSClient
from .const import (
    CONF_BANK_CODE,
    CONF_CONNECTION_TYPE,
    CONF_CUSTOMER_ID,
    CONF_EB_APP_ID,
    CONF_EB_ASPSP_NAME,
    CONF_EB_COUNTRY,
    CONF_EB_PRIVATE_KEY,
    CONF_EB_SESSION_ID,
    CONF_EB_VALID_UNTIL,
    CONF_FETCH_TRANSACTIONS,
    CONF_LOGIN,
    CONF_PIN,
    CONF_PRODUCT_ID,
    CONF_SCAN_INTERVAL,
    CONF_SERVER,
    CONF_TAN_MEDIUM,
    CONF_TRANSACTION_DAYS,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_FINTS,
    DEFAULT_FETCH_TRANSACTIONS,
    DEFAULT_PRODUCT_ID,
    DEFAULT_PSD2_FETCH_TRANSACTIONS,
    DEFAULT_PSD2_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TRANSACTION_DAYS,
    DOMAIN,
    MIN_PSD2_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .enable_banking import EnableBankingClient, normalize_psd2_product_name
from .mariadb_kv import HubStore

_LOGGER = logging.getLogger(__name__)


class FinTSDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to manage polling FinTS or PSD2/Enable Banking accounts and balances."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the banking coordinator."""
        self.entry = entry
        self.connection_type = str(
            entry.data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_FINTS)
        )
        is_psd2 = self.connection_type == CONNECTION_TYPE_ENABLE_BANKING
        default_interval = (
            DEFAULT_PSD2_SCAN_INTERVAL if is_psd2 else DEFAULT_SCAN_INTERVAL
        )
        min_interval = MIN_PSD2_SCAN_INTERVAL if is_psd2 else MIN_SCAN_INTERVAL
        interval_seconds = entry.options.get(
            CONF_SCAN_INTERVAL,
            entry.data.get(CONF_SCAN_INTERVAL, default_interval),
        )
        scan_interval = timedelta(seconds=max(interval_seconds, min_interval))
        self._psd2_store: HubStore | None = (
            HubStore(hass, 1, f"{DOMAIN}.psd2_cache.{entry.entry_id}")
            if is_psd2
            else None
        )
        self._psd2_cached_at: datetime | None = None
        self._delta_store = HubStore(hass, 1, f"{DOMAIN}.delta.{entry.entry_id}")
        self._delta_meta: dict[str, Any] | None = None
        self._force_full_sync = False

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=scan_interval,
        )

        tx_days = entry.options.get(
            CONF_TRANSACTION_DAYS,
            entry.data.get(CONF_TRANSACTION_DAYS, DEFAULT_TRANSACTION_DAYS),
        )
        self._configured_tx_days = max(1, int(tx_days))
        default_fetch_tx = (
            DEFAULT_PSD2_FETCH_TRANSACTIONS if is_psd2 else DEFAULT_FETCH_TRANSACTIONS
        )
        fetch_tx = bool(
            entry.options.get(
                CONF_FETCH_TRANSACTIONS,
                entry.data.get(CONF_FETCH_TRANSACTIONS, default_fetch_tx),
            )
        )

        if self.connection_type == CONNECTION_TYPE_ENABLE_BANKING:
            self.client: FinTSClient | EnableBankingClient = EnableBankingClient(
                hass=hass,
                app_id=entry.data[CONF_EB_APP_ID],
                private_key_pem=entry.data[CONF_EB_PRIVATE_KEY],
                aspsp_name=entry.data[CONF_EB_ASPSP_NAME],
                country=entry.data.get(CONF_EB_COUNTRY, "DE"),
                session_id=entry.data.get(CONF_EB_SESSION_ID, ""),
                valid_until=entry.data.get(CONF_EB_VALID_UNTIL),
                transaction_days=tx_days,
                fetch_transactions=fetch_tx,
            )
        else:
            self.client = FinTSClient(
                hass=hass,
                bank_code=entry.data[CONF_BANK_CODE],
                login=entry.data[CONF_LOGIN],
                pin=entry.data[CONF_PIN],
                server=entry.data[CONF_SERVER],
                customer_id=entry.data.get(CONF_CUSTOMER_ID),
                product_id=entry.options.get(
                    CONF_PRODUCT_ID,
                    entry.data.get(CONF_PRODUCT_ID, DEFAULT_PRODUCT_ID),
                ),
                tan_medium=entry.options.get(
                    CONF_TAN_MEDIUM,
                    entry.data.get(CONF_TAN_MEDIUM),
                ),
                transaction_days=tx_days,
                fetch_transactions=fetch_tx,
            )
        self.last_update: datetime | None = None
        self._consecutive_failures: int = 0

    async def async_try_load_psd2_cache(self) -> bool:
        """Load cached PSD2 data on startup to avoid burning the 4/day polling quota."""
        if self._psd2_store is None:
            return False
        cached = await self._psd2_store.async_load()
        if not isinstance(cached, dict) or not isinstance(cached.get("data"), dict):
            return False
        cached_at_str = cached.get("cached_at")
        if not isinstance(cached_at_str, str):
            return False
        try:
            cached_at = datetime.fromisoformat(cached_at_str)
        except ValueError:
            return False
        if cached_at.tzinfo is None:
            cached_at = cached_at.replace(tzinfo=UTC)
        self._psd2_cached_at = cached_at
        age_seconds = (datetime.now(UTC) - cached_at).total_seconds()
        interval_seconds = (
            self.update_interval.total_seconds()
            if self.update_interval
            else DEFAULT_PSD2_SCAN_INTERVAL
        )
        if age_seconds < interval_seconds:
            data = self._normalize_cached_psd2_data(dict(cached["data"]))
            data["stale"] = age_seconds > 57600  # >16h
            self.async_set_updated_data(data)
            self.last_update = cached_at
            _LOGGER.debug(
                "Using cached PSD2 balances for %s (age %.0fs < %ss) to preserve 4/day quota",
                self.entry.title,
                age_seconds,
                interval_seconds,
            )
            return True
        # Populate self.data so graceful fallback works even if boot catch-up fails
        self.data = self._normalize_cached_psd2_data(dict(cached["data"]))
        return False

    def _normalize_cached_psd2_data(self, data: dict[str, Any]) -> dict[str, Any]:
        """Normalize cached PSD2 account product names so raw enums never leak."""
        accounts = data.get("accounts")
        if not isinstance(accounts, dict):
            return data
        aspsp_name = str(
            data.get("bank_name") or self.entry.data.get(CONF_EB_ASPSP_NAME) or ""
        )
        normalized_accounts: dict[str, Any] = {}
        for acc_key, acc in accounts.items():
            if isinstance(acc, dict):
                acc_copy = dict(acc)
                acc_copy["product_name"] = normalize_psd2_product_name(
                    str(acc_copy.get("product_name") or ""),
                    aspsp_name,
                    str(acc_copy.get("owner_name") or ""),
                )
                normalized_accounts[acc_key] = acc_copy
            else:
                normalized_accounts[acc_key] = acc
        data["accounts"] = normalized_accounts
        return data

    def _create_auth_repair_issue(self) -> None:
        """Create an HA Repair issue when bank authentication/consent needs renewal."""
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"auth_renewal_required_{self.entry.entry_id}",
            is_fixable=True,
            is_persistent=True,
            severity=ir.IssueSeverity.ERROR,
            data={"entry_id": self.entry.entry_id},
            translation_key="auth_renewal_required",
            translation_placeholders={
                "bank": str(self.entry.title or "Bank"),
            },
        )

    def _clear_auth_repair_issue(self) -> None:
        """Remove auth renewal repair issue once connection succeeds."""
        ir.async_delete_issue(
            self.hass, DOMAIN, f"auth_renewal_required_{self.entry.entry_id}"
        )

    def _update_psd2_expiry_notification(self, data: dict[str, Any]) -> None:
        """Create a fixable HA Repair issue when PSD2 consent expires in < 8 days."""
        if self.connection_type != CONNECTION_TYPE_ENABLE_BANKING:
            return
        repair_id = f"psd2_consent_expiring_{self.entry.entry_id}"
        days_rem = data.get("psd2_days_remaining")
        bank = str(data.get("bank_name") or self.entry.title)
        if isinstance(days_rem, int) and days_rem < 8:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                repair_id,
                is_fixable=True,
                is_persistent=True,
                severity=ir.IssueSeverity.WARNING,
                data={"entry_id": self.entry.entry_id},
                translation_key="psd2_consent_expiring",
                translation_placeholders={
                    "bank": bank,
                    "days": str(max(days_rem, 0)),
                },
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, repair_id)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch the latest banking data from FinTS or PSD2/Enable Banking."""
        if self._delta_meta is None:
            loaded_meta = await self._delta_store.async_load()
            self._delta_meta = loaded_meta if isinstance(loaded_meta, dict) else {}

        if self._force_full_sync or not self._delta_meta.get("initial_full_sync_done"):
            self.client.transaction_days = self._configured_tx_days
        else:
            last_dt_raw = str(self._delta_meta.get("last_tx_date") or "")[:10]
            try:
                last_dt = date.fromisoformat(last_dt_raw)
                delta_days = max(3, (datetime.now(UTC).date() - last_dt).days + 3)
                self.client.transaction_days = min(self._configured_tx_days, delta_days)
            except ValueError:
                self.client.transaction_days = self._configured_tx_days

        try:
            new_data = await self.client.async_fetch_all_data()
        except ConfigEntryAuthFailed:
            # HA Core raises config_entry_reauth_finance_hub automatically for ConfigEntryAuthFailed;
            # delete any stale custom auth_renewal_required issue to avoid duplicate repairs.
            self._clear_auth_repair_issue()
            raise
        except UpdateFailed as err:
            if (
                self.entry.options.get("keep_cached_on_unavailable", True)
                and isinstance(self.data, dict)
                and self.data
            ):
                _LOGGER.warning(
                    "Poll failed for %s (%s); serving cached balances to avoid unavailable state",
                    self.entry.title,
                    err,
                )
                fallback = dict(self.data)
                fallback["last_error"] = str(err)
                fallback["last_update_success"] = False
                fallback["stale"] = True
                return fallback
            raise

        now = datetime.now(UTC)
        self.last_update = now
        if new_data.get("tan_required"):
            self._create_auth_repair_issue()
        if new_data.get("tan_required") and self.data:
            # Preserve existing accounts and balances during pending 2FA challenge
            preserved = dict(self.data)
            preserved["tan_required"] = True
            preserved["last_update_success"] = False
            if "auth" in new_data:
                preserved["auth"] = new_data["auth"]
            return preserved

        if not new_data.get("tan_required"):
            self._clear_auth_repair_issue()
            if self.client.fetch_transactions:
                max_tx_dt = ""
                for acc in (new_data.get("accounts") or {}).values():
                    if not isinstance(acc, dict):
                        continue
                    for tx in acc.get("transactions") or []:
                        if isinstance(tx, dict):
                            dt = str(tx.get("date") or "")[:10]
                            if len(dt) == 10 and dt > max_tx_dt:
                                max_tx_dt = dt
                prev_dt = str((self._delta_meta or {}).get("last_tx_date") or "")[:10]
                if max_tx_dt:
                    new_delta_meta = {
                        "initial_full_sync_done": True,
                        "last_tx_date": max_tx_dt,
                    }
                elif prev_dt:
                    new_delta_meta = {
                        "initial_full_sync_done": True,
                        "last_tx_date": prev_dt,
                    }
                else:
                    new_delta_meta = {
                        "initial_full_sync_done": True,
                        "last_tx_date": (now - timedelta(days=7)).strftime("%Y-%m-%d"),
                    }
                delta_changed = new_delta_meta != self._delta_meta
                self._delta_meta = new_delta_meta
                self._force_full_sync = False
                if delta_changed:
                    await self._delta_store.async_save(self._delta_meta)

        if self._psd2_store is not None:
            new_data["stale"] = False
            new_data["last_error"] = None
            self._psd2_cached_at = now
            await self._psd2_store.async_save(
                {"cached_at": now.isoformat(), "data": new_data}
            )
            self._update_psd2_expiry_notification(new_data)

        hub_coord = self.hass.data.get(DOMAIN, {}).get("_hub_coordinator")
        if hub_coord is not None:
            self.hass.async_create_task(hub_coord.async_recompute())
        return new_data
