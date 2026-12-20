"""Background WebSocket keep-alive & tr_refresh token rotation for Trade Republic."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_TR_DEVICE_ID,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    DOMAIN,
)
from .traderepublic_api import CannotConnectError, InvalidAuthError
from .traderepublic_auth import (
    async_refresh_session,
    generate_device_id,
    is_jwt_expired,
    jwt_issued_at,
)

_LOGGER = logging.getLogger(__name__)


class TradeRepublicWSKeeper:
    """Rotates tr_session via tr_refresh every ~240s and keeps WS session alive."""

    def __init__(
        self,
        hass: HomeAssistant,
        phone_number: str,
        pin: str,
        session_token: str,
        *,
        entry: ConfigEntry | None = None,
        refresh_token: str = "",
        device_id: str = "",
        interval_seconds: int = 180,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._phone = phone_number
        self._pin = pin
        self._token = session_token
        self._refresh_token = refresh_token
        self._device_id = device_id or generate_device_id()
        self._interval = max(90, min(interval_seconds, 210))
        self._task: asyncio.Task[None] | None = None
        self._rotate_lock = asyncio.Lock()
        self.last_ok: bool = False
        from .mariadb_kv import HubStore

        self._token_store = (
            HubStore(hass, 1, f"{DOMAIN}_tr_tokens_{entry.entry_id}")
            if entry is not None
            else None
        )

    @property
    def session_token(self) -> str:
        """Return the current in-memory session token."""
        return self._token

    @property
    def refresh_token(self) -> str:
        """Return the current in-memory refresh token."""
        return self._refresh_token

    @property
    def device_id(self) -> str:
        """Return the persistent device ID for Trade Republic headers."""
        return self._device_id

    def update_tokens(
        self,
        session_token: str,
        refresh_token: str | None = None,
        device_id: str | None = None,
    ) -> None:
        """Update in-memory tokens and persist to HA Storage."""
        self._token = session_token
        if refresh_token is not None:
            self._refresh_token = refresh_token
        if device_id:
            self._device_id = device_id
        self._auth_rejected = False
        if self._token_store is not None:
            self._hass.async_create_task(self.async_save_tokens())

    async def async_save_tokens(self) -> None:
        """Persist current tokens to HA Storage immediately."""
        if self._token_store is None:
            return
        with contextlib.suppress(Exception):
            await self._token_store.async_save(
                {
                    CONF_TR_SESSION_TOKEN: self._token,
                    CONF_TR_REFRESH_TOKEN: self._refresh_token,
                    CONF_TR_DEVICE_ID: self._device_id,
                    "last_refresh_at": int(time.time()),
                }
            )

    async def async_load_tokens(self) -> None:
        """Restore persisted rotated tokens if newer than ConfigEntry."""
        if self._token_store is None:
            return
        saved = await self._token_store.async_load()
        if not isinstance(saved, dict):
            return
        saved_dev = str(saved.get(CONF_TR_DEVICE_ID) or "")
        if saved_dev and (
            not self._entry or not self._entry.data.get(CONF_TR_DEVICE_ID)
        ):
            self._device_id = saved_dev
        saved_sess = str(saved.get(CONF_TR_SESSION_TOKEN) or "")
        saved_ref = str(saved.get(CONF_TR_REFRESH_TOKEN) or "")
        if saved_sess and (
            not self._token or jwt_issued_at(saved_sess) >= jwt_issued_at(self._token)
        ):
            self._token = saved_sess
            if saved_ref:
                self._refresh_token = saved_ref
        elif saved_ref and not self._refresh_token:
            self._refresh_token = saved_ref

    def start(self) -> None:
        """Start background keep-alive loop if not already running."""
        if self._task is not None and not self._task.done():
            return
        self._task = self._hass.async_create_background_task(
            self._run(), name="fints_traderepublic_ws_keeper"
        )

    async def async_stop(self) -> None:
        """Cancel background keep-alive loop cleanly and flush tokens."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self._task = None
        await self.async_save_tokens()

    def _next_sleep_seconds(self) -> float:
        """Compute adaptive sleep until JWT nears expiry (min 60s, max self._interval)."""
        if self._token:
            parts = self._token.strip().split(".")
            if len(parts) >= 2:
                with contextlib.suppress(Exception):
                    import base64

                    padded = parts[1] + "=" * (-len(parts[1]) % 4)
                    payload = json.loads(base64.urlsafe_b64decode(padded))
                    exp = payload.get("exp")
                    if exp is not None:
                        remaining = int(exp) - int(time.time()) - 120
                        return float(max(60, min(remaining, self._interval)))
        return float(self._interval)

    async def async_rotate_now(self, *, force: bool = False) -> bool:
        """Rotate tr_session via tr_refresh and persist into Store."""
        if not self._refresh_token:
            return False
        async with self._rotate_lock:
            if not force and not is_jwt_expired(self._token, leeway_seconds=120):
                return True
            import aiohttp

            http_session = None
            with contextlib.suppress(Exception):
                candidate = async_get_clientsession(self._hass)
                if isinstance(candidate, aiohttp.ClientSession):
                    http_session = candidate
            tokens = await async_refresh_session(
                http_session,
                self._token,
                self._refresh_token,
                device_id=self._device_id,
            )
            prev_refresh = self._refresh_token
            self._token = tokens["session_token"]
            if tokens.get("refresh_token"):
                self._refresh_token = tokens["refresh_token"]
            self.last_ok = True
            await self.async_save_tokens()
            if self._entry is not None and (
                self._refresh_token != prev_refresh
                or self._entry.data.get(CONF_TR_DEVICE_ID) != self._device_id
            ):
                self._hass.data.setdefault(DOMAIN, {}).setdefault(
                    "_ignore_next_reload", set()
                ).add(self._entry.entry_id)
                new_data = {
                    **self._entry.data,
                    CONF_TR_SESSION_TOKEN: self._token,
                    CONF_TR_REFRESH_TOKEN: self._refresh_token,
                    CONF_TR_DEVICE_ID: self._device_id,
                }
                self._hass.config_entries.async_update_entry(self._entry, data=new_data)
            return True

    async def _run(self) -> None:
        await self.async_load_tokens()
        if self._refresh_token and is_jwt_expired(self._token, leeway_seconds=180):
            with contextlib.suppress(Exception):
                await self.async_rotate_now()

        backoff = self._interval
        while True:
            sleep_for = self._next_sleep_seconds()
            try:
                if self._refresh_token and is_jwt_expired(
                    self._token, leeway_seconds=120
                ):
                    await self.async_rotate_now()
                    sleep_for = self._next_sleep_seconds()
                backoff = self._interval
            except asyncio.CancelledError:
                raise
            except InvalidAuthError as err:
                self.last_ok = False
                if not getattr(self, "_auth_rejected", False):
                    self._auth_rejected = True
                    _LOGGER.warning(
                        "Trade Republic session refresh rejected (%s); pausing background refresh until re-authenticated.",
                        err,
                    )
                return
            except CannotConnectError as err:
                self.last_ok = False
                _LOGGER.debug("Trade Republic REST refresh transient error: %s", err)
                backoff = min(backoff * 2, 1800)
                sleep_for = float(backoff)
            except Exception as err:  # noqa: BLE001
                self.last_ok = False
                _LOGGER.debug("Trade Republic keeper unexpected error: %s", err)
                backoff = min(backoff * 2, 1800)
                sleep_for = float(backoff)
            await asyncio.sleep(sleep_for + random.randint(5, 20))
