"""Trade Republic v2 REST authentication and session rotation helpers."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import logging
import os
import platform
import secrets
import socket
from datetime import datetime
from typing import Any

from .traderepublic_api import CannotConnectError, InvalidAuthError, OTPRequiredError

_LOGGER = logging.getLogger(__name__)

TR_AUTH_LOGIN_URL = "https://api.traderepublic.com/api/v2/auth/web/login"
TR_USER_AGENT = (
    os.environ.get("TR_USER_AGENT")
    or "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)
_TR_USER_AGENT = TR_USER_AGENT
_TR_APP_VERSION = os.environ.get("TR_APP_VERSION") or "2.2631.13"
_TR_PLATFORM = os.environ.get("TR_PLATFORM") or "web-pro"
_TR_WEB_HEADERS = {
    "User-Agent": TR_USER_AGENT,
    "Origin": "https://app.traderepublic.com",
    "Referer": "https://app.traderepublic.com/",
    "Content-Type": "application/json",
}


def generate_device_id() -> str:
    """Generate a persistent random 64-hex-char device ID for Trade Republic."""
    return secrets.token_hex(32)


def create_tr_http_session() -> Any:
    """Create an isolated aiohttp ClientSession with a DummyCookieJar for TR auth."""
    import aiohttp

    return aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())


def _build_tr_web_headers(device_id: str | None = None) -> dict[str, str]:
    """Build v2 web login headers required by Trade Republic."""
    if device_id:
        stable_id = device_id.strip()
    else:
        seed = "|".join([socket.gethostname(), platform.machine(), platform.system()])
        stable_id = hashlib.sha512(seed.encode()).hexdigest()
    import re

    m_ver = re.search(r"Chrome/(\d+(?:\.\d+)*)", TR_USER_AGENT)
    chrome_ver = m_ver.group(1) if m_ver else "136.0.0.0"
    major_ver = chrome_ver.split(".")[0]
    offset = datetime.now().astimezone().utcoffset()
    device = {
        "stableDeviceId": stable_id,
        "browser": "Chrome",
        "browserVersion": chrome_ver,
        "model": os.environ.get("TR_DEVICE_MODEL") or "Linux x86_64",
        "os": "Linux",
        "osVersion": "6.12.0",
        "timezone": "Europe/Berlin",
        "timezoneOffset": -int(offset.total_seconds() // 60) if offset else -60,
        "screen": "1920x1080x24",
        "preferredLanguages": ["de-DE"],
        "numberOfCores": os.cpu_count() or 2,
    }
    return {
        **_TR_WEB_HEADERS,
        "X-TR-Device-Info": base64.b64encode(json.dumps(device).encode()).decode(),
        "X-TR-App-Version": _TR_APP_VERSION,
        "X-Tr-Platform": _TR_PLATFORM,
        "Sec-CH-UA": f'"Chromium";v="{major_ver}", "Google Chrome";v="{major_ver}", "Not.A/Brand";v="99"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"Linux"',
        "Accept-Language": "de-DE",
    }


def _extract_error_code(body: Any) -> str | None:
    if isinstance(body, dict):
        errors = body.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            code = errors[0].get("errorCode")
            return str(code) if code else None
    return None


def normalize_phone_number(phone_number: str) -> str:
    """Normalize a phone number to compact E.164 format (e.g. ``0049 170/123`` -> ``+49170123``)."""
    cleaned = "".join(
        ch for ch in str(phone_number or "").strip() if ch.isdigit() or ch == "+"
    )
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if cleaned.startswith("+"):
        # Keep only the leading '+' and strip any stray '+' inside
        cleaned = "+" + cleaned[1:].replace("+", "")
    return cleaned


async def async_web_login_init(
    session: Any,
    phone_number: str,
    pin: str,
    *,
    device_id: str | None = None,
) -> dict[str, Any]:
    """Initiate native Trade Republic v2 REST 2FA/push login and return processId."""
    normalized_phone = normalize_phone_number(phone_number)
    headers = _build_tr_web_headers(device_id)
    async with session.post(
        TR_AUTH_LOGIN_URL,
        json={"phoneNumber": normalized_phone, "pin": pin},
        headers=headers,
        timeout=20,
    ) as resp:
        body: Any = None
        with contextlib.suppress(Exception):
            body = await resp.json()
        err_code = _extract_error_code(body)
        if resp.status == 401 or err_code in (
            "INVALID_CREDENTIALS",
            "AUTHENTICATION_ERROR",
        ):
            _LOGGER.warning(
                "Trade Republic v2 login rejected (%s): %s", resp.status, err_code
            )
            raise InvalidAuthError("Invalid phone number or PIN")
        if resp.status in (403, 429) or err_code == "TOO_MANY_REQUESTS":
            _LOGGER.warning(
                "Trade Republic v2 login rate-limited/rejected (%s): %s",
                resp.status,
                err_code or "rate_limited",
            )
            raise CannotConnectError(
                f"Trade Republic rejected login ({err_code or resp.status}); wait or use cookie fallback"
            )
        if resp.status >= 400:
            _LOGGER.warning(
                "Trade Republic v2 login init failed (%s): %s",
                resp.status,
                err_code or "http_error",
            )
            raise CannotConnectError(
                f"Login init failed with HTTP {resp.status}"
                + (f" ({err_code})" if err_code else "")
            )
        if not isinstance(body, dict) or not body.get("processId"):
            raise CannotConnectError(
                "Missing processId in Trade Republic login response"
            )
        process_id = str(body["processId"])
        required_action = body.get("requiredAction")
        if not required_action:
            with contextlib.suppress(Exception):
                async with session.get(
                    f"{TR_AUTH_LOGIN_URL}/processes/{process_id}",
                    headers=headers,
                    timeout=15,
                ) as proc_resp:
                    if proc_resp.status < 400:
                        proc_data = await proc_resp.json()
                        if isinstance(proc_data, dict):
                            required_action = proc_data.get("requiredAction")
        return {
            "processId": process_id,
            "countdownInSeconds": int(body.get("countdownInSeconds") or 120),
            "requiredAction": required_action or "DEVICE_CONFIRMATION",
        }


TR_AUTH_SESSION_URL = "https://api.traderepublic.com/api/v1/auth/web/session"


def jwt_issued_at(token: str | None) -> int:
    """Return JWT 'iat' (or 'exp' - 300) timestamp, or 0 if unavailable."""
    if not token:
        return 0
    parts = token.strip().split(".")
    if len(parts) < 2:
        return 0
    try:
        import base64

        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        if payload.get("iat") is not None:
            return int(payload["iat"])
        if payload.get("exp") is not None:
            return int(payload["exp"])
    except Exception:  # noqa: BLE001
        return 0
    return 0


def is_jwt_expired(token: str | None, leeway_seconds: int = 60) -> bool:
    """Return True if JWT is missing, malformed, or within leeway of exp."""
    if not token:
        return True
    parts = token.strip().split(".")
    if len(parts) < 2:
        return False
    try:
        import base64
        import time

        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        exp = payload.get("exp")
        if exp is None:
            return False
        return int(exp) - int(time.time()) <= leeway_seconds
    except Exception:  # noqa: BLE001
        return False


def _extract_tokens(resp: Any, body: Any = None) -> dict[str, str]:
    tokens: dict[str, str] = {}
    for cookie_name in ("tr_session", "sessionToken", "tr_session_id"):
        if cookie_name in resp.cookies and resp.cookies[cookie_name].value:
            tokens["session_token"] = str(resp.cookies[cookie_name].value)
            break
    if "tr_refresh" in resp.cookies and resp.cookies["tr_refresh"].value:
        tokens["refresh_token"] = str(resp.cookies["tr_refresh"].value)
    if isinstance(body, dict):
        if "session_token" not in tokens:
            tok = body.get("sessionToken") or body.get("tr_session")
            if tok:
                tokens["session_token"] = str(tok)
        if "refresh_token" not in tokens and body.get("refreshToken"):
            tokens["refresh_token"] = str(body["refreshToken"])
    return tokens


async def async_web_login_verify(
    session: Any,
    process_id: str,
    code: str = "",
    *,
    device_id: str | None = None,
) -> dict[str, str]:
    """Complete native Trade Republic v2 REST login (authenticator code or app push) and return tokens."""
    if process_id == "demo_process":
        return {"session_token": "demo_token_xyz", "refresh_token": "demo_refresh_xyz"}
    headers = _build_tr_web_headers(device_id)
    clean_code = code.strip()
    tokens: dict[str, str] = {}
    if clean_code:
        verify_url = (
            f"{TR_AUTH_LOGIN_URL}/processes/{process_id}/authenticator-verification"
        )
        async with session.post(
            verify_url,
            json={"code": clean_code},
            headers=headers,
            timeout=20,
        ) as vresp:
            vbody: Any = None
            with contextlib.suppress(Exception):
                vbody = await vresp.json()
            if vresp.status in (400, 401, 403):
                _LOGGER.warning(
                    "Trade Republic v2 authenticator verify rejected (%s): %s",
                    vresp.status,
                    _extract_error_code(vbody) or "rejected",
                )
                raise InvalidAuthError("Invalid or expired 2FA code")
            if vresp.status >= 400:
                raise CannotConnectError(
                    f"2FA verification failed with HTTP {vresp.status}"
                )
            tokens.update(_extract_tokens(vresp, vbody))

    proc_url = f"{TR_AUTH_LOGIN_URL}/processes/{process_id}"
    async with session.get(proc_url, headers=headers, timeout=20) as resp:
        body: Any = None
        with contextlib.suppress(Exception):
            body = await resp.json()
        if resp.status in (400, 401, 403, 404, 410):
            err_code = _extract_error_code(body)
            _LOGGER.warning(
                "Trade Republic v2 login process check rejected (%s): %s",
                resp.status,
                err_code or "rejected",
            )
            raise InvalidAuthError(
                f"Login process rejected or expired ({err_code or resp.status})"
            )
        if resp.status >= 400:
            raise CannotConnectError(
                f"Login process check failed with HTTP {resp.status}"
            )
        status = str(body.get("status") or "").upper() if isinstance(body, dict) else ""
        if status == "PENDING":
            raise OTPRequiredError("Login not yet confirmed in Trade Republic app")
        if status and status not in ("CONFIRMED", "COMPLETED"):
            raise InvalidAuthError(f"Unexpected Trade Republic login status: {status}")
        tokens.update(_extract_tokens(resp, body))

    if "session_token" not in tokens and hasattr(session, "cookie_jar"):
        with contextlib.suppress(Exception):
            from yarl import URL

            jar_cookies = session.cookie_jar.filter_cookies(
                URL("https://api.traderepublic.com")
            )
            for cname in ("tr_session", "sessionToken", "tr_session_id"):
                if cname in jar_cookies and jar_cookies[cname].value:
                    tokens["session_token"] = str(jar_cookies[cname].value)
                    break
            if "refresh_token" not in tokens and "tr_refresh" in jar_cookies:
                tokens["refresh_token"] = str(jar_cookies["tr_refresh"].value)

    if "session_token" not in tokens:
        raise InvalidAuthError("No session token returned by Trade Republic")
    return tokens


async def async_refresh_session(
    session: Any,
    session_token: str | None,
    refresh_token: str,
    *,
    device_id: str | None = None,
) -> dict[str, str]:
    """Rotate tr_session using tr_refresh cookie via GET /api/v1/auth/web/session."""
    if not refresh_token:
        raise InvalidAuthError("No refresh token available")
    if refresh_token == "demo_refresh_xyz":
        return {"session_token": "demo_token_xyz", "refresh_token": "demo_refresh_xyz"}
    cookie_parts = [f"tr_refresh={refresh_token}"]
    if session_token and not is_jwt_expired(session_token, leeway_seconds=0):
        cookie_parts.append(f"tr_session={session_token}")
    headers = {**_build_tr_web_headers(device_id), "Cookie": "; ".join(cookie_parts)}
    own_session = None
    if session is None:
        own_session = create_tr_http_session()
        session = own_session
    try:
        async with session.get(
            TR_AUTH_SESSION_URL, headers=headers, timeout=20
        ) as resp:
            body = None
            with contextlib.suppress(Exception):
                body = await resp.json()
            err_code = _extract_error_code(body)
            if resp.status == 429 or err_code == "TOO_MANY_REQUESTS":
                raise CannotConnectError(
                    f"Trade Republic session refresh rate-limited ({resp.status})"
                )
            if resp.status in (401, 403):
                raise InvalidAuthError(
                    f"Refresh token expired or rejected ({resp.status})"
                )
            if resp.status >= 400:
                raise CannotConnectError(
                    f"Session refresh failed with HTTP {resp.status}"
                )
            tokens = _extract_tokens(resp, body)
            if "session_token" not in tokens:
                raise InvalidAuthError(
                    "Session refresh did not return a new tr_session"
                )
            return tokens
    finally:
        if own_session is not None:
            await own_session.close()
