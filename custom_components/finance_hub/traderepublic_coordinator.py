"""Data Update Coordinator for native Trade Republic accounts inside ha-fints."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

try:
    from homeassistant.helpers.update_coordinator import (  # type: ignore[attr-defined]
        UpdateFailedUnreachable,
    )
except ImportError:
    UpdateFailedUnreachable = UpdateFailed

from .const import (
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    CONF_TR_ADDON_HOST,
    CONF_TR_ADDON_PORT,
    CONF_TR_ADDON_TOKEN,
    CONF_TR_ADDON_URL,
    CONF_TR_AUTH_MODE,
    CONF_TR_DEVICE_ID,
    CONF_TR_INTEREST_RATE,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_SESSION_TOKEN,
    DEFAULT_TR_ADDON_HOST,
    DEFAULT_TR_ADDON_PORT,
    DEFAULT_TR_AUTH_MODE,
    DEFAULT_TR_INTEREST_RATE,
    DEFAULT_TR_SCAN_INTERVAL,
    DOMAIN,
    MIN_TR_SCAN_INTERVAL,
    TR_AUTH_MODE_ADDON,
    TR_STARTUP_CACHE_GRACE_SECONDS,
)
from .mariadb_kv import HubStore
from .traderepublic_addon import TradeRepublicAddonClient
from .traderepublic_api import (
    CannotConnectError,
    InvalidAuthError,
    OTPRequiredError,
    TradeRepublicAPIClient,
)
from .traderepublic_auth import is_jwt_expired

_LOGGER = logging.getLogger(__name__)


class TradeRepublicNativeCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch Trade Republic portfolio, cash, exemption, savings plans & positions."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.phone_number: str = str(entry.data.get(CONF_TR_PHONE_NUMBER, ""))
        self.config_entry = entry
        self._backoff_until: datetime | None = None
        self._consecutive_failures: int = 0
        self._last_success: datetime | None = None
        self._force_update: bool = False
        self._has_fetched_live: bool = False
        self._reauth_notified: bool = False
        self._failed_token: str | None = None
        self.addon_detected: bool = False
        self.addon_url: str = ""
        self.addon_logged_in: bool = False
        self.store: HubStore = HubStore(
            hass, 1, f"{DOMAIN}_tr_{self.phone_number.replace('+', '')}"
        )
        configured = entry.options.get(
            CONF_SCAN_INTERVAL,
            entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_TR_SCAN_INTERVAL),
        )
        interval_seconds = max(MIN_TR_SCAN_INTERVAL, int(configured))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"Trade Republic {self.phone_number}",
            update_interval=timedelta(seconds=interval_seconds),
        )

    async def async_load_cache(self) -> None:
        """Load cached TR portfolio from HA storage for restart-resistance."""
        cache = await self.store.async_load()
        if isinstance(cache, dict):
            self.data = cache
            if "last_success" in cache:
                try:
                    self._last_success = datetime.fromisoformat(cache["last_success"])
                except (ValueError, TypeError):
                    self._last_success = None

    def _create_tr_reauth_repair_issue(self) -> None:
        """Create a fixable HA Repair issue when the native TR session expires."""
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"auth_renewal_required_{self.config_entry.entry_id}",
            is_fixable=True,
            is_persistent=True,
            severity=ir.IssueSeverity.ERROR,
            data={"entry_id": self.config_entry.entry_id},
            translation_key="auth_renewal_required",
            translation_placeholders={
                "bank": str(self.config_entry.title or "Trade Republic"),
            },
        )

    def _clear_tr_reauth_repair_issue(self) -> None:
        """Clear the TR auth renewal repair issue after successful live authentication."""
        ir.async_delete_issue(
            self.hass, DOMAIN, f"auth_renewal_required_{self.config_entry.entry_id}"
        )

    def _configured_interest_rate(self) -> float | None:
        raw = self.config_entry.options.get(
            CONF_TR_INTEREST_RATE,
            self.config_entry.data.get(CONF_TR_INTEREST_RATE, DEFAULT_TR_INTEREST_RATE),
        )
        if raw is None or (
            isinstance(raw, str) and raw.strip().lower() in ("", "ecb", "auto")
        ):
            return None
        return float(raw)

    def _try_psd2_fallback(self) -> dict[str, Any] | None:
        """Synthesize portfolio data from a paired Trade Republic PSD2 (Enable Banking) entry."""
        domain_data = self.hass.data.get(DOMAIN, {})
        if not isinstance(domain_data, dict):
            return None
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if "trade republic" not in (entry.title or "").lower():
                continue
            if entry.entry_id == self.config_entry.entry_id:
                continue
            coord = domain_data.get(entry.entry_id)
            if coord is None or not getattr(coord, "data", None):
                continue
            eb_data = coord.data
            if not isinstance(eb_data, dict):
                continue
            raw_accounts = eb_data.get("accounts")
            accounts = (
                list(raw_accounts.values())
                if isinstance(raw_accounts, dict)
                else (raw_accounts if isinstance(raw_accounts, list) else [])
            )
            total_balance = eb_data.get("total_balance")
            cash = float(
                total_balance
                if total_balance is not None
                else sum(
                    float(a.get("balance") or 0.0)
                    for a in accounts
                    if isinstance(a, dict)
                )
            )
            cached = dict(self.data) if isinstance(self.data, dict) else {}
            raw_h = cached.get("holdings")
            h_list = list(raw_h.values()) if isinstance(raw_h, dict) else (raw_h if isinstance(raw_h, list) else [])
            if h_list:
                depot = sum(float(h.get("market_value") or h.get("value") or 0.0) for h in h_list if isinstance(h, dict))
            elif cached.get("net_value") is not None:
                depot = max(0.0, float(cached.get("net_value") or 0.0) - float(cached.get("available_cash") or 0.0))
            else:
                depot = float(cached.get("total_depot") or 0.0)
            depot = round(depot, 2)
            net_val = round(cash + depot, 2)
            return {
                **cached, "available_cash": cash, "net_value": net_val,
                "cash_balance": cash, "total_cash": cash, "total_depot": depot,
                "total_net_worth": net_val, "psd2_fallback": True,
                "stale": False, "last_success": datetime.now(UTC).isoformat(),
            }
        return None

    async def _async_fetch_addon_portfolio(self) -> dict[str, Any] | None:
        """Auto-probe and fetch live portfolio payload from TR companion add-on."""
        addon_url = (
            str(
                self.config_entry.options.get(
                    CONF_TR_ADDON_URL, self.config_entry.data.get(CONF_TR_ADDON_URL, "")
                )
                or ""
            )
            .strip()
            .rstrip("/")
        )
        addon_host = str(
            self.config_entry.options.get(
                CONF_TR_ADDON_HOST,
                self.config_entry.data.get(CONF_TR_ADDON_HOST, DEFAULT_TR_ADDON_HOST),
            )
            or DEFAULT_TR_ADDON_HOST
        ).strip()
        addon_port = int(
            self.config_entry.options.get(
                CONF_TR_ADDON_PORT,
                self.config_entry.data.get(CONF_TR_ADDON_PORT, DEFAULT_TR_ADDON_PORT),
            )
            or DEFAULT_TR_ADDON_PORT
        )
        addon_token = str(
            self.config_entry.options.get(
                CONF_TR_ADDON_TOKEN, self.config_entry.data.get(CONF_TR_ADDON_TOKEN, "")
            )
            or ""
        ).strip()
        auth_mode = str(
            self.config_entry.options.get(
                CONF_TR_AUTH_MODE,
                self.config_entry.data.get(CONF_TR_AUTH_MODE, DEFAULT_TR_AUTH_MODE),
            )
            or DEFAULT_TR_AUTH_MODE
        )
        if not addon_url and auth_mode != TR_AUTH_MODE_ADDON:
            return None
        try:
            async with TradeRepublicAddonClient(
                hass=self.hass,
                addon_url=addon_url,
                addon_host=addon_host,
                addon_port=addon_port,
                addon_token=addon_token,
            ) as client:
                found_url, status = await client.async_probe_status()
                self.addon_detected = bool(found_url)
                self.addon_url = found_url or ""
                self.addon_logged_in = bool(status and status.get("is_logged_in"))
                if not found_url:
                    return None
                _, body = await client.async_fetch_portfolio(preferred_url=found_url)
                return body
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("TR companion add-on portfolio fetch failed: %s", err)
            return None

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch updated Trade Republic portfolio data with anti-ban protection."""
        if (
            not self._force_update
            and self._backoff_until
            and datetime.now(UTC) < self._backoff_until
        ):
            return self.data or {}

        if (
            not self._force_update
            and not self._has_fetched_live
            and self._last_success is not None
            and self.data
            and (datetime.now(UTC) - self._last_success)
            < timedelta(seconds=TR_STARTUP_CACHE_GRACE_SECONDS)
            and (
                self.data.get("net_value", 0.0) > 0.0
                or self.data.get("available_cash", 0.0) > 0.0
            )
        ):
            return self.data

        domain_data = self.hass.data.setdefault(DOMAIN, {})
        fetch_lock: asyncio.Lock = domain_data.setdefault(
            "tr_fetch_lock", asyncio.Lock()
        )
        keeper = domain_data.get(f"{self.config_entry.entry_id}_tr_keeper")
        session_token = (
            keeper.session_token
            if keeper is not None and keeper.session_token
            else (
                self.config_entry.data.get(CONF_TR_SESSION_TOKEN)
                or self.config_entry.data.get("session_token")
            )
        )
        if (
            not self._force_update
            and getattr(self, "_reauth_notified", False)
            and session_token == getattr(self, "_failed_token", None)
        ):
            if (
                self.config_entry.options.get("keep_cached_on_unavailable", True)
                and self.data
            ):
                cached = dict(self.data)
                cached["stale"] = True
                return cached
            raise ConfigEntryAuthFailed(
                "Trade Republic authentication failed. Please re-authenticate."
            )

        async with fetch_lock:
            is_first = self._last_success is None
            if not self._force_update and not is_first:
                await asyncio.sleep(random.uniform(5.0, 20.0))
            else:
                self._force_update = False

            if (
                keeper is not None
                and not getattr(keeper, "_auth_rejected", False)
                and is_jwt_expired(session_token, leeway_seconds=120)
            ):
                try:
                    if await keeper.async_rotate_now():
                        session_token = keeper.session_token
                        self._reauth_notified = False
                        self._failed_token = None
                except CannotConnectError as conn_err:
                    self._consecutive_failures += 1
                    wait_min = min(60, 5 * (2 ** (self._consecutive_failures - 1)))
                    self._backoff_until = datetime.now(UTC) + timedelta(
                        minutes=wait_min
                    )
                    _LOGGER.warning(
                        "Trade Republic proactive refresh temporarily unavailable (%s); backing off %d min and keeping cached data.",
                        str(conn_err) or type(conn_err).__name__,
                        wait_min,
                    )
                    if self.data:
                        cached = dict(self.data)
                        cached["stale"] = True
                        return cached
                    raise UpdateFailedUnreachable(
                        f"Trade Republic refresh temporarily unavailable: {str(conn_err) or type(conn_err).__name__}"
                    ) from conn_err
                except InvalidAuthError as rot_err:
                    keeper._auth_rejected = True
                    return self._handle_tr_auth_failure(rot_err, session_token)
                except Exception as rot_err:  # noqa: BLE001
                    _LOGGER.debug(
                        "Trade Republic proactive refresh failed unexpectedly (%s); keeping cached data.",
                        str(rot_err) or type(rot_err).__name__,
                    )
                    if self.data:
                        cached = dict(self.data)
                        cached["stale"] = True
                        return cached

            addon_data = await self._async_fetch_addon_portfolio()
            if addon_data is not None:
                self._consecutive_failures = 0
                self._backoff_until = None
                self._last_success = datetime.now(UTC)
                self._has_fetched_live = True
                self._reauth_notified = False
                self._failed_token = None
                self._clear_tr_reauth_repair_issue()
                addon_data["last_success"] = self._last_success.isoformat()
                await self.store.async_save(addon_data)
                return addon_data

            pin = str(self.config_entry.data.get(CONF_PIN, ""))
            tr_device_id = (
                keeper.device_id
                if keeper is not None and keeper.device_id
                else str(self.config_entry.data.get(CONF_TR_DEVICE_ID) or "")
            )
            client = TradeRepublicAPIClient(
                self.phone_number,
                pin,
                session_token=session_token,
                device_id=tr_device_id or None,
            )
            try:
                await client.connect()
                if not await client.verify_session():
                    raise InvalidAuthError(
                        "Trade Republic session could not be verified"
                    )
                if keeper is not None:
                    keeper.last_ok = True
                data = await client.fetch_portfolio_data(
                    interest_rate=self._configured_interest_rate(),
                    include_positions=True,
                    include_timeline=True,
                )
                self._consecutive_failures = 0
                self._backoff_until = None
                self._last_success = datetime.now(UTC)
                self._has_fetched_live = True
                self._reauth_notified = False
                self._failed_token = None
                self._clear_tr_reauth_repair_issue()
                data["last_success"] = self._last_success.isoformat()
                await self.store.async_save(data)
                return data
            except InvalidAuthError as err:
                if keeper is not None and keeper.refresh_token:
                    try:
                        rotated = await keeper.async_rotate_now(force=True)
                    except CannotConnectError as conn_err:
                        self._consecutive_failures += 1
                        wait_min = min(60, 5 * (2 ** (self._consecutive_failures - 1)))
                        self._backoff_until = datetime.now(UTC) + timedelta(
                            minutes=wait_min
                        )
                        if self.data:
                            return self.data
                        raise UpdateFailedUnreachable(
                            f"Trade Republic refresh temporarily unavailable: {conn_err}"
                        ) from conn_err
                    except InvalidAuthError:
                        rotated = False
                    if rotated:
                        await client.close()
                        client = TradeRepublicAPIClient(
                            self.phone_number,
                            pin,
                            session_token=keeper.session_token,
                            device_id=keeper.device_id or tr_device_id or None,
                        )
                        await client.connect()
                        if await client.verify_session():
                            keeper.last_ok = True
                            data = await client.fetch_portfolio_data(
                                interest_rate=self._configured_interest_rate(),
                                include_positions=True,
                                include_timeline=True,
                            )
                            self._consecutive_failures = 0
                            self._backoff_until = None
                            self._last_success = datetime.now(UTC)
                            self._has_fetched_live = True
                            self._reauth_notified = False
                            self._failed_token = None
                            self._clear_tr_reauth_repair_issue()
                            data["last_success"] = self._last_success.isoformat()
                            await self.store.async_save(data)
                            return data
                if keeper is not None:
                    keeper._auth_rejected = True
                return self._handle_tr_auth_failure(err, session_token)
            except OTPRequiredError as err:
                if keeper is not None:
                    keeper._auth_rejected = True
                return self._handle_tr_auth_failure(err, session_token)
            except CannotConnectError as err:
                self._consecutive_failures += 1
                wait_min = min(60, 5 * (2 ** (self._consecutive_failures - 1)))
                self._backoff_until = datetime.now(UTC) + timedelta(minutes=wait_min)
                if self.data:
                    return self.data
                raise UpdateFailedUnreachable(
                    f"Error communicating with Trade Republic: {err}"
                ) from err
            finally:
                await client.close()

    def _handle_tr_auth_failure(
        self, err: Exception, session_token: str | None
    ) -> dict[str, Any]:
        """Pause retries on expired/rejected TR auth, log once, and fall back or raise."""
        # Clear any stale custom repair issue so HA's native reauth repair is not duplicated.
        self._clear_tr_reauth_repair_issue()
        self._failed_token = session_token
        already_notified = getattr(self, "_reauth_notified", False)
        if not already_notified:
            self._reauth_notified = True
            self.config_entry.async_start_reauth(self.hass)
        if (psd2_data := self._try_psd2_fallback()) is not None:
            if not already_notified:
                _LOGGER.info(
                    "Trade Republic native session expired (%s); using PSD2 fallback.",
                    err,
                )
            return psd2_data
        if not already_notified:
            _LOGGER.warning(
                "Trade Republic authentication failed (%s). Re-authentication required.",
                err,
            )
        else:
            _LOGGER.debug("Trade Republic still awaiting re-authentication (%s).", err)
        if (
            self.config_entry.options.get("keep_cached_on_unavailable", True)
            and self.data
        ):
            cached = dict(self.data)
            cached["stale"] = True
            return cached
        raise ConfigEntryAuthFailed(
            "Trade Republic authentication failed. Please re-authenticate."
        ) from err
