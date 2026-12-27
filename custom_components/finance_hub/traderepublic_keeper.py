"""Background WebSocket keep-alive & tr_refresh token rotation for Trade Republic."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import random
import time
from collections.abc import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant

from .const import (
    CONF_TR_DEVICE_ID,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    DEFAULT_TR_ADDON_PORT,
    DOMAIN,
)
from .traderepublic_api import CannotConnectError, InvalidAuthError
from .traderepublic_auth import (
    TR_USER_AGENT,
    async_refresh_session,
    create_tr_http_session,
    generate_device_id,
    is_jwt_expired,
    jwt_issued_at,
)

_LOGGER = logging.getLogger(__name__)
TR_WS_URL = "wss://api.traderepublic.com"
_TR_WS_CONNECT_MSG = (
    'connect 31 {"locale":"de","platformId":"webtrading",'
    '"platformVersion":"chrome - 146.0.0",'
    '"clientId":"app.traderepublic.com","clientVersion":"2.2631.13"}'
)


class TradeRepublicWSKeeper:
    """Maintains persistent WS keepalive and rotates tr_session via tr_refresh."""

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
        ws_keepalive: bool = True,
        addon_url: str = "",
        addon_token: str = "",
        addon_host: str = "",
        addon_port: int = DEFAULT_TR_ADDON_PORT,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._phone = phone_number
        self._pin = pin
        self._token = session_token
        self._refresh_token = refresh_token
        self._device_id = device_id or generate_device_id()
        self._interval = max(60, min(interval_seconds, 300))
        self._ws_keepalive = ws_keepalive
        self._addon_url = addon_url.strip().rstrip("/")
        self._addon_token = addon_token.strip()
        self._addon_host = addon_host.strip()
        self._addon_port = int(addon_port or DEFAULT_TR_ADDON_PORT)
        self._task: asyncio.Task[None] | None = None
        self._ws_task: asyncio.Task[None] | None = None
        self._unsub_stop: Callable[[], None] | None = None
        self._rotate_lock = asyncio.Lock()
        self._auth_rejected_flag: bool = False
        self._reauth_triggered: bool = False
        self._auth_reset_event: asyncio.Event = asyncio.Event()
        self._auth_reset_event.set()
        self.last_ok: bool = False
        self.ws_connected: bool = False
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

    @property
    def addon_url(self) -> str:
        """Return configured companion add-on URL, if any."""
        return self._addon_url

    @property
    def _auth_rejected(self) -> bool:
        return self._auth_rejected_flag

    @_auth_rejected.setter
    def _auth_rejected(self, value: bool) -> None:
        self._auth_rejected_flag = bool(value)
        if self._auth_rejected_flag:
            self._auth_reset_event.clear()
        else:
            self._auth_reset_event.set()

    def clear_auth_rejected(self) -> None:
        """Reset auth circuit breaker after successful re-authentication."""
        self._auth_rejected = False
        self._reauth_triggered = False

    def _notify_reauth_once(self) -> None:
        """Trigger native HA reauth once and clear stale custom repair issues."""
        if self._reauth_triggered or self._entry is None:
            return
        self._reauth_triggered = True
        from homeassistant.helpers import issue_registry as ir

        with contextlib.suppress(Exception):
            ir.async_delete_issue(
                self._hass, DOMAIN, f"auth_renewal_required_{self._entry.entry_id}"
            )
        if hasattr(self._entry, "async_start_reauth"):
            self._entry.async_start_reauth(self._hass)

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
        self.clear_auth_rejected()
        if self._token_store is not None:
            self._hass.async_create_task(self.async_save_tokens())

    async def async_save_tokens(self) -> None:
        """Persist current tokens and device_id to HA Storage immediately."""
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

    def _sync_entry_data(self) -> None:
        """Write tokens and persistent device_id back into ConfigEntry."""
        if self._entry is None:
            return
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

    async def async_load_tokens(self) -> None:
        """Restore persisted rotated tokens and device_id if newer than ConfigEntry."""
        if self._token_store is not None:
            saved = await self._token_store.async_load()
            if isinstance(saved, dict):
                saved_dev = str(saved.get(CONF_TR_DEVICE_ID) or "")
                if saved_dev and (
                    not self._entry or not self._entry.data.get(CONF_TR_DEVICE_ID)
                ):
                    self._device_id = saved_dev
                saved_sess = str(saved.get(CONF_TR_SESSION_TOKEN) or "")
                saved_ref = str(saved.get(CONF_TR_REFRESH_TOKEN) or "")
                if saved_sess and (
                    not self._token
                    or jwt_issued_at(saved_sess) >= jwt_issued_at(self._token)
                ):
                    self._token = saved_sess
                    if saved_ref:
                        self._refresh_token = saved_ref
                elif saved_ref and (
                    not self._refresh_token
                    or jwt_issued_at(saved_ref) > jwt_issued_at(self._refresh_token)
                ):
                    self._refresh_token = saved_ref
                    if saved_dev:
                        self._device_id = saved_dev
        # Persist newly generated device_id immediately so restarts never rotate it
        if self._entry is not None and not self._entry.data.get(CONF_TR_DEVICE_ID):
            await self.async_save_tokens()
            self._sync_entry_data()

    async def _async_pull_addon_tokens(self) -> dict[str, str] | None:
        """Auto-probe and pull fresh tokens from the Trade Republic companion add-on."""
        from .traderepublic_addon import TradeRepublicAddonClient

        try:
            async with TradeRepublicAddonClient(
                hass=self._hass,
                addon_url=self._addon_url,
                addon_token=self._addon_token,
                addon_host=self._addon_host,
                addon_port=self._addon_port,
            ) as client:
                found_url, body = await client.async_fetch_session()
                if found_url and not self._addon_url:
                    self._addon_url = found_url
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("TR companion add-on token pull unavailable: %s", err)
            return None
        if not isinstance(body, dict) or not body.get("session_token"):
            return None
        return {
            "session_token": str(body["session_token"]),
            "refresh_token": str(body.get("refresh_token") or ""),
            "device_id": str(body.get("device_id") or ""),
        }

    def start(self) -> None:
        """Start background refresh loop, WS keepalive, and shutdown flush hook."""
        if self._unsub_stop is None and hasattr(self._hass, "bus"):

            async def _on_ha_stop(_event: Event) -> None:
                self._unsub_stop = None
                await self.async_stop()

            self._unsub_stop = self._hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STOP, _on_ha_stop
            )
        if self._task is None or self._task.done():
            self._task = self._hass.async_create_background_task(
                self._run(), name="fints_traderepublic_ws_keeper"
            )
        if self._ws_keepalive and (self._ws_task is None or self._ws_task.done()):
            self._ws_task = self._hass.async_create_background_task(
                self._run_ws_keepalive(), name="fints_traderepublic_ws_socket"
            )

    async def async_stop(self) -> None:
        """Cancel background tasks cleanly and flush tokens + device_id."""
        unsub = self._unsub_stop
        self._unsub_stop = None
        if unsub is not None:
            with contextlib.suppress(ValueError, KeyError, Exception):
                unsub()
        for attr in ("_ws_task", "_task"):
            task: asyncio.Task[None] | None = getattr(self, attr, None)
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            setattr(self, attr, None)
        self.ws_connected = False
        await self.async_save_tokens()

    def _next_sleep_seconds(self) -> float:
        """Compute adaptive sleep until JWT nears expiry (min 60s, max self._interval)."""
        if self._token:
            parts = self._token.strip().split(".")
            if len(parts) >= 2:
                with contextlib.suppress(Exception):
                    padded = parts[1] + "=" * (-len(parts[1]) % 4)
                    payload = json.loads(base64.urlsafe_b64decode(padded))
                    exp = payload.get("exp")
                    if exp is not None:
                        remaining = int(exp) - int(time.time()) - 120
                        return float(max(60, min(remaining, self._interval)))
        return float(self._interval)

    async def async_rotate_now(self, *, force: bool = False) -> bool:
        """Rotate tr_session via companion add-on or isolated native tr_refresh."""
        async with self._rotate_lock:
            if not force and not is_jwt_expired(self._token, leeway_seconds=120):
                return True
            prev_refresh = self._refresh_token
            prev_dev = self._device_id
            tokens = await self._async_pull_addon_tokens()
            if tokens is None:
                if not self._refresh_token:
                    return False
                async with create_tr_http_session() as http_session:
                    tokens = await async_refresh_session(
                        http_session,
                        self._token,
                        self._refresh_token,
                        device_id=self._device_id,
                    )
            self._token = tokens["session_token"]
            if tokens.get("refresh_token"):
                self._refresh_token = tokens["refresh_token"]
            if tokens.get("device_id"):
                self._device_id = tokens["device_id"]
            self._auth_rejected = False
            self.last_ok = True
            await self.async_save_tokens()
            if self._entry is not None and (
                self._refresh_token != prev_refresh
                or self._device_id != prev_dev
                or self._entry.data.get(CONF_TR_DEVICE_ID) != self._device_id
            ):
                self._sync_entry_data()
            return True

    async def _run_ws_keepalive(self) -> None:
        """Maintain a persistent authenticated wss://api.traderepublic.com connection."""
        import aiohttp

        backoff = 5.0
        while True:
            if self._auth_rejected or not self._token:
                self.ws_connected = False
                if self._auth_rejected:
                    await self._auth_reset_event.wait()
                else:
                    await asyncio.sleep(30)
                continue
            active_token = self._token
            headers = {
                "Origin": "https://app.traderepublic.com",
                "User-Agent": TR_USER_AGENT,
                "Cookie": f"tr_session={active_token}",
            }
            try:
                async with (
                    create_tr_http_session() as session,
                    session.ws_connect(
                        TR_WS_URL,
                        headers=headers,
                        heartbeat=30.0,
                        timeout=aiohttp.ClientWSTimeout(ws_close=10.0),
                    ) as ws,
                ):
                    await ws.send_str(_TR_WS_CONNECT_MSG)
                    ack = await asyncio.wait_for(ws.receive(), timeout=15.0)
                    if ack.type != aiohttp.WSMsgType.TEXT or not str(
                        ack.data
                    ).startswith("connected"):
                        raise CannotConnectError(
                            f"TR WS keepalive unexpected ack: {ack.type}"
                        )
                    self.ws_connected = True
                    self.last_ok = True
                    backoff = 5.0
                    while not ws.closed:
                        if self._auth_rejected or self._token != active_token:
                            break
                        await ws.send_str(f"echo {int(time.time() * 1000)}")
                        try:
                            msg = await asyncio.wait_for(ws.receive(), timeout=35.0)
                            if msg.type in (
                                aiohttp.WSMsgType.CLOSE,
                                aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.ERROR,
                            ):
                                break
                        except TimeoutError:
                            # Send another echo on next iteration
                            continue
            except asyncio.CancelledError:
                self.ws_connected = False
                raise
            except Exception as err:  # noqa: BLE001
                self.ws_connected = False
                if getattr(err, "status", None) == 401:
                    if self._refresh_token or self._addon_url:
                        try:
                            if await self.async_rotate_now(force=True):
                                backoff = 5.0
                                continue
                        except CannotConnectError as rot_conn_err:
                            _LOGGER.debug(
                                "TR WS keepalive 401 refresh transiently failed: %s",
                                rot_conn_err,
                            )
                            await asyncio.sleep(backoff + random.uniform(0.5, 3.5))
                            backoff = min(backoff * 2, 120.0)
                            continue
                        except InvalidAuthError as rot_auth_err:
                            _LOGGER.debug(
                                "TR WS keepalive 401 refresh rejected: %s",
                                rot_auth_err,
                            )
                    if not self._auth_rejected:
                        self._auth_rejected = True
                        _LOGGER.warning(
                            "Trade Republic WS keepalive rejected (HTTP 401); pausing reconnect until re-authenticated. Open Settings → Devices & Services → Finance & Banking Hub to re-authenticate."
                        )
                        self._notify_reauth_once()
                    continue
                _LOGGER.debug("Trade Republic WS keepalive reconnecting: %s", err)
            else:
                self.ws_connected = False
                if self._token != active_token and not self._auth_rejected:
                    # Token rotated cleanly; reconnect immediately with new tr_session
                    continue
            await asyncio.sleep(backoff + random.uniform(0.5, 3.5))
            backoff = min(backoff * 2, 120.0)

    async def _run(self) -> None:
        await self.async_load_tokens()
        if (self._refresh_token or self._addon_url) and is_jwt_expired(
            self._token, leeway_seconds=180
        ):
            with contextlib.suppress(Exception):
                await self.async_rotate_now()

        backoff = self._interval
        while True:
            sleep_for = self._next_sleep_seconds()
            try:
                if (self._refresh_token or self._addon_url) and is_jwt_expired(
                    self._token, leeway_seconds=120
                ):
                    await self.async_rotate_now()
                    sleep_for = self._next_sleep_seconds()
                backoff = self._interval
            except asyncio.CancelledError:
                raise
            except InvalidAuthError as err:
                self.last_ok = False
                if not self._auth_rejected:
                    self._auth_rejected = True
                    _LOGGER.warning(
                        "Trade Republic session refresh rejected (%s); pausing background refresh until re-authenticated. Open Settings → Devices & Services → Finance & Banking Hub to re-authenticate.",
                        err,
                    )
                    self._notify_reauth_once()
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
