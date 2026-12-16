"""Tests for Trade Republic persistent session rotation and token loading."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.const import (
    CONF_TR_DEVICE_ID,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
)
from custom_components.finance_hub.traderepublic_api import CannotConnectError
from custom_components.finance_hub.traderepublic_auth import (
    _build_tr_web_headers,
    async_refresh_session,
    jwt_issued_at,
)
from custom_components.finance_hub.traderepublic_keeper import TradeRepublicWSKeeper


def _make_jwt(iat: int, exp: int) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256"}').decode().rstrip("=")
    payload = (
        base64.urlsafe_b64encode(json.dumps({"iat": iat, "exp": exp}).encode())
        .decode()
        .rstrip("=")
    )
    return f"{header}.{payload}.sig"


@pytest.mark.asyncio
async def test_keeper_concurrent_rotate_only_calls_refresh_once() -> None:
    """Concurrent async_rotate_now calls share _rotate_lock and do not double-spend tr_refresh."""
    hass = MagicMock()
    hass.data = {}
    entry = MagicMock()
    entry.entry_id = "e1"
    now = int(time.time())
    expired_tok = _make_jwt(now - 400, now - 10)
    fresh_tok = _make_jwt(now, now + 300)

    keeper = TradeRepublicWSKeeper(
        hass,
        "+49176000",
        "1234",
        expired_tok,
        entry=entry,
        refresh_token="ref_1",
    )
    keeper._token_store = MagicMock()
    keeper._token_store.async_save = AsyncMock()

    calls = 0

    async def fake_refresh(_sess, _tok, _ref, **_kwargs):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return {"session_token": fresh_tok, "refresh_token": "ref_2"}

    with patch(
        "custom_components.finance_hub.traderepublic_keeper.async_refresh_session",
        side_effect=fake_refresh,
    ):
        r1, r2 = await asyncio.gather(
            keeper.async_rotate_now(), keeper.async_rotate_now()
        )

    assert r1 is True and r2 is True
    assert calls == 1
    assert keeper.session_token == fresh_tok
    assert keeper.refresh_token == "ref_2"


@pytest.mark.asyncio
async def test_keeper_load_tokens_keeps_newer_config_entry_token() -> None:
    """async_load_tokens does not overwrite a fresher login token with an older Store token."""
    hass = MagicMock()
    entry = MagicMock()
    entry.entry_id = "e1"
    now = int(time.time())
    old_tok = _make_jwt(now - 1000, now - 700)
    new_tok = _make_jwt(now, now + 300)

    keeper = TradeRepublicWSKeeper(
        hass, "+49176000", "1234", new_tok, entry=entry, refresh_token="new_ref"
    )
    keeper._token_store = MagicMock()
    keeper._token_store.async_load = AsyncMock(
        return_value={
            CONF_TR_SESSION_TOKEN: old_tok,
            CONF_TR_REFRESH_TOKEN: "old_ref",
        }
    )

    await keeper.async_load_tokens()
    assert keeper.session_token == new_tok
    assert keeper.refresh_token == "new_ref"
    assert jwt_issued_at(new_tok) > jwt_issued_at(old_tok)


@pytest.mark.asyncio
async def test_refresh_session_sends_both_refresh_and_session_cookies() -> None:
    """async_refresh_session includes both tr_refresh and tr_session in Cookie header."""
    resp = MagicMock()
    resp.status = 200
    resp.cookies = {}
    resp.json = AsyncMock(
        return_value={"sessionToken": "new_s", "refreshToken": "new_r"}
    )
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=resp)
    cm.__aexit__ = AsyncMock(return_value=None)
    session = MagicMock()
    session.get = MagicMock(return_value=cm)

    tokens = await async_refresh_session(session, "cur_s", "cur_r")
    assert tokens == {"session_token": "new_s", "refresh_token": "new_r"}
    cookie_hdr = session.get.call_args.kwargs["headers"]["Cookie"]
    assert "tr_refresh=cur_r" in cookie_hdr
    assert "tr_session=cur_s" in cookie_hdr


@pytest.mark.asyncio
async def test_refresh_session_429_raises_cannot_connect_not_invalid_auth() -> None:
    """HTTP 429 rate-limit during refresh must raise CannotConnectError, not InvalidAuthError."""
    resp = MagicMock()
    resp.status = 429
    resp.cookies = {}
    resp.json = AsyncMock(return_value={"errors": [{"errorCode": "TOO_MANY_REQUESTS"}]})
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=resp)
    cm.__aexit__ = AsyncMock(return_value=None)
    session = MagicMock()
    session.get = MagicMock(return_value=cm)

    with pytest.raises(CannotConnectError):
        await async_refresh_session(session, "cur_s", "cur_r", device_id="dev123")


@pytest.mark.asyncio
async def test_keeper_skips_config_entry_write_when_only_session_rotates() -> None:
    """ConfigEntry.data is not rewritten on every tr_session rotation when refresh_token & device_id are unchanged."""
    hass = MagicMock()
    hass.data = {}
    hass.config_entries = MagicMock()
    entry = MagicMock()
    entry.entry_id = "e1"
    entry.data = {CONF_TR_DEVICE_ID: "stable_dev_1"}
    now = int(time.time())
    expired_tok = _make_jwt(now - 400, now - 10)
    fresh_tok = _make_jwt(now, now + 300)

    keeper = TradeRepublicWSKeeper(
        hass,
        "+49176000",
        "1234",
        expired_tok,
        entry=entry,
        refresh_token="ref_same",
        device_id="stable_dev_1",
    )
    keeper._token_store = MagicMock()
    keeper._token_store.async_save = AsyncMock()

    with patch(
        "custom_components.finance_hub.traderepublic_keeper.async_refresh_session",
        new=AsyncMock(
            return_value={"session_token": fresh_tok, "refresh_token": "ref_same"}
        ),
    ):
        ok = await keeper.async_rotate_now()

    assert ok is True
    assert keeper.session_token == fresh_tok
    keeper._token_store.async_save.assert_awaited_once()
    hass.config_entries.async_update_entry.assert_not_called()


def test_build_tr_web_headers_uses_persistent_device_id() -> None:
    """Persisted device_id overrides hostname-derived stableDeviceId."""
    hdrs = _build_tr_web_headers("my_persistent_device_id_abc")
    raw = hdrs["X-TR-Device-Info"]
    decoded = json.loads(base64.b64decode(raw).decode())
    assert decoded["stableDeviceId"] == "my_persistent_device_id_abc"
    assert decoded["osVersion"] == "6.12.0"
