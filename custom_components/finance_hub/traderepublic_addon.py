"""HTTP client for auto-discovering and talking to the Trade Republic companion add-on."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
from typing import Any
from urllib.parse import urlparse

import aiohttp

from .const import (
    DEFAULT_TR_ADDON_HOST,
    DEFAULT_TR_ADDON_PORT,
    TR_ADDON_CONTAINER_HOSTS,
    TR_ADDON_SLUG_BASE,
)

try:
    from faserf_ha_templates.addon_discovery import (
        FASERF_STABLE_REPO_HASH,
        async_find_supervisor_addons,
        build_addon_candidate_hosts,
    )
except ImportError:
    from .addon_discovery import (
        FASERF_STABLE_REPO_HASH,
        async_find_supervisor_addons,
        build_addon_candidate_hosts,
    )

_LOGGER = logging.getLogger(__name__)

_SUPERVISOR_PROXY_HOSTS = frozenset({"supervisor", "hassio"})
_TRUSTED_ADDON_HOSTS = frozenset(
    {
        *_SUPERVISOR_PROXY_HOSTS,
        "localhost",
        "127.0.0.1",
        "::1",
        *(h.lower() for h in TR_ADDON_CONTAINER_HOSTS),
    }
)
_METADATA_HOSTS = frozenset(
    {
        ".".join(("169", "254", "169", "254")),
        ".".join(("169", "254", "170", "2")),
        "metadata.google.internal",
        "metadata.goog",
        ".".join(("100", "100", "100", "200")),  # Alibaba Cloud metadata
        "fd00:ec2::254",
    }
)


def _normalize_host(raw_host: str | None) -> str:
    return (raw_host or "").strip().lower().strip("[]")


def _extract_host_port(url: str) -> tuple[str | None, int | None]:
    raw = (url or "").strip()
    if not raw:
        return None, None
    parsed = urlparse(raw if "://" in raw else f"http://{raw}")
    return parsed.hostname, parsed.port


def _is_forbidden_ip_or_metadata(host: str) -> bool:
    if not host or host in _METADATA_HOSTS:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_link_local or ip.is_unspecified or ip.is_multicast


def is_allowed_addon_url(
    url: str,
    *,
    allowed_hosts: set[str] | frozenset[str] | None = None,
    allow_private: bool = False,
) -> bool:
    """Return True only for http(s) URLs targeting trusted Supervisor/configured add-on hosts."""
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        return False
    if parsed.username or parsed.password:
        return False
    host = _normalize_host(parsed.hostname)
    if _is_forbidden_ip_or_metadata(host):
        return False
    normalized_allow = {_normalize_host(h) for h in (allowed_hosts or ()) if h}
    if host in _TRUSTED_ADDON_HOSTS or host in normalized_allow:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    return bool(allow_private and ip.is_private)


def is_supervisor_token_target(url: str) -> bool:
    """Return True only when url points directly at the Supervisor proxy or trusted add-on container host."""
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
        return False
    host = _normalize_host(parsed.hostname)
    if _is_forbidden_ip_or_metadata(host):
        return False
    return host in _TRUSTED_ADDON_HOSTS


def build_configured_addon_hosts(
    configured_url: str = "", configured_host: str = ""
) -> set[str]:
    """Return normalized host allowlist derived from trusted config and Supervisor aliases."""
    hosts: set[str] = set(_TRUSTED_ADDON_HOSTS)
    if configured_url:
        parsed_host, _ = _extract_host_port(configured_url)
        norm = _normalize_host(parsed_host)
        if norm and not _is_forbidden_ip_or_metadata(norm):
            hosts.add(norm)
    norm_cfg = _normalize_host(configured_host)
    if norm_cfg and not _is_forbidden_ip_or_metadata(norm_cfg):
        hosts.add(norm_cfg)
    return hosts


def suggest_default_addon_host() -> str:
    """Return the best static default add-on host (stable Supervisor slug if running under HA OS)."""
    if os.getenv("SUPERVISOR_TOKEN") or os.getenv("SUPERVISOR") or os.getenv("HASSIO"):
        return f"{FASERF_STABLE_REPO_HASH}-traderepublic"
    return DEFAULT_TR_ADDON_HOST


async def async_detect_addon_hint(hass: Any | None) -> tuple[str, int, str]:
    """Auto-detect installed/running TR companion add-on host, port, and state."""
    port = DEFAULT_TR_ADDON_PORT
    if hass is not None:
        sup_addons = await async_find_supervisor_addons(hass, TR_ADDON_SLUG_BASE, port)
        if sup_addons:
            best = sup_addons[0]
            return best.host, port, best.state
        if os.getenv("SUPERVISOR_TOKEN") or os.getenv("SUPERVISOR") or os.getenv("HASSIO"):
            return suggest_default_addon_host(), port, "not_installed"
    return suggest_default_addon_host(), port, "unknown"


class TradeRepublicAddonClient:
    """Auto-probing client for the Trade Republic Session Keeper companion add-on."""

    def __init__(
        self,
        *,
        hass: Any | None = None,
        addon_url: str = "",
        addon_host: str = "",
        addon_port: int = DEFAULT_TR_ADDON_PORT,
        addon_token: str = "",
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._hass = hass
        self._addon_url = addon_url.strip().rstrip("/")
        self._addon_host = addon_host.strip()
        self._addon_port = int(addon_port or DEFAULT_TR_ADDON_PORT)
        self._addon_token = addon_token.strip()
        self._session = session
        self._owns_session = session is None
        self._allowed_hosts = build_configured_addon_hosts(
            self._addon_url, self._addon_host
        )

    def _is_allowed_url(self, url: str) -> bool:
        return is_allowed_addon_url(url, allowed_hosts=self._allowed_hosts)

    def _build_headers(self, url: str = "") -> dict[str, str]:
        headers: dict[str, str] = {}
        if url and not self._is_allowed_url(url):
            return headers
        if self._addon_token:
            headers["Authorization"] = f"Bearer {self._addon_token}"
            return headers
        if url and is_supervisor_token_target(url):
            supervisor_token = os.getenv("SUPERVISOR_TOKEN", "").strip()
            if supervisor_token:
                headers["Authorization"] = f"Bearer {supervisor_token}"
        return headers

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
            self._owns_session = True
        return self._session

    async def close(self) -> None:
        """Close owned aiohttp session if open."""
        if (
            self._owns_session
            and self._session is not None
            and not self._session.closed
        ):
            await self._session.close()

    async def __aenter__(self) -> TradeRepublicAddonClient:
        return self

    async def __aexit__(self, _exc_type: Any, _exc_val: Any, _exc_tb: Any) -> None:
        await self.close()

    def get_candidate_urls(
        self,
        *,
        preferred_url: str = "",
        preferred_host: str = "",
        preferred_port: int | None = None,
    ) -> list[str]:
        """Return ordered, deduplicated base URLs to probe for the companion add-on."""
        urls: list[str] = []

        def _add(url: str) -> None:
            clean = url.strip().rstrip("/")
            if not clean or clean in urls:
                return
            if not self._is_allowed_url(clean):
                _LOGGER.warning("Ignoring disallowed TR add-on URL: %s", clean)
                return
            urls.append(clean)

        if preferred_url:
            _add(preferred_url)
        if self._addon_url:
            _add(self._addon_url)

        port = int(preferred_port or self._addon_port or DEFAULT_TR_ADDON_PORT)
        if self._addon_url:
            _, url_port = _extract_host_port(self._addon_url)
            if url_port and preferred_port is None:
                port = url_port

        extra: list[str] = []
        for h in (preferred_host, self._addon_host):
            hs = (h or "").strip()
            if hs and hs not in ("localhost", "127.0.0.1", DEFAULT_TR_ADDON_HOST):
                extra.append(hs)
        hosts = build_addon_candidate_hosts(
            TR_ADDON_SLUG_BASE,
            extra_hosts=extra,
            include_loopback=True,
        )
        for h in TR_ADDON_CONTAINER_HOSTS:
            if h not in hosts:
                hosts.append(h)

        ports = [port]
        if DEFAULT_TR_ADDON_PORT not in ports:
            ports.append(DEFAULT_TR_ADDON_PORT)

        for p in ports:
            for host in hosts:
                _add(f"http://{host}:{p}")
        return urls

    async def _get_json(
        self,
        url: str,
        *,
        timeout_seconds: float = 3.0,
        allow_401: bool = False,
    ) -> dict[str, Any] | None:
        if not self._is_allowed_url(url):
            _LOGGER.warning("Blocked disallowed TR add-on GET URL: %s", url)
            return None
        session = await self._get_session()
        headers = self._build_headers(url)
        try:
            async with session.get(
                url,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout_seconds),
            ) as resp:
                if resp.status == 401 and allow_401:
                    return {"_http_status": 401}
                if resp.status >= 400:
                    _LOGGER.debug("TR add-on %s returned HTTP %s", url, resp.status)
                    return None
                payload: Any = await resp.json(content_type=None)
                return payload if isinstance(payload, dict) else None
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.debug("TR add-on probe %s unreachable: %s", url, err)
            return None

    async def _post_json_with_status(
        self, url: str, payload: dict[str, Any], *, timeout_seconds: float = 20.0
    ) -> tuple[int, dict[str, Any] | None]:
        if not self._is_allowed_url(url):
            _LOGGER.warning("Blocked disallowed TR add-on POST URL: %s", url)
            return 0, None
        session = await self._get_session()
        headers = {**self._build_headers(url), "Content-Type": "application/json"}
        try:
            async with session.post(
                url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout_seconds),
            ) as resp:
                body: Any = None
                try:
                    body = await resp.json(content_type=None)
                except ValueError:
                    body = None
                if resp.status >= 400:
                    _LOGGER.debug("TR add-on POST %s returned HTTP %s", url, resp.status)
                return resp.status, (body if isinstance(body, dict) else None)
        except TimeoutError as err:
            _LOGGER.warning("TR add-on POST %s timed out: %s", url, err)
            return 504, {"error": "addon_login_timeout"}
        except aiohttp.ClientError as err:
            _LOGGER.debug("TR add-on POST %s failed: %s", url, err)
            return 0, None

    async def _post_json(
        self, url: str, payload: dict[str, Any], *, timeout_seconds: float = 20.0
    ) -> dict[str, Any] | None:
        status, body = await self._post_json_with_status(
            url, payload, timeout_seconds=timeout_seconds
        )
        return body if 200 <= status < 400 else None

    async def async_probe_status(
        self,
        *,
        preferred_url: str = "",
        preferred_host: str = "",
        preferred_port: int | None = None,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Find the first reachable companion add-on base URL (hassio first, parallel probe)."""
        sup_urls: list[str] = []
        if self._hass is not None:
            sup_addons = await async_find_supervisor_addons(
                self._hass, TR_ADDON_SLUG_BASE, self._addon_port
            )
            port = int(preferred_port or self._addon_port or DEFAULT_TR_ADDON_PORT)
            for addon in sup_addons:
                norm = _normalize_host(addon.host)
                if norm and not _is_forbidden_ip_or_metadata(norm):
                    self._allowed_hosts.add(norm)
                if addon.state == "started":
                    cand = f"http://{addon.host}:{port}"
                    if cand not in sup_urls:
                        sup_urls.append(cand)

        base_urls = self.get_candidate_urls(
            preferred_url=preferred_url,
            preferred_host=preferred_host,
            preferred_port=preferred_port,
        )
        candidates: list[str] = []
        for u in (*sup_urls, *base_urls):
            if u and u not in candidates and self._is_allowed_url(u):
                candidates.append(u)

        async def _probe_one(base: str) -> tuple[str, dict[str, Any] | None]:
            data = await self._get_json(f"{base}/api/health", timeout_seconds=2.5)
            if data is not None and data.get("status") == "online":
                return base, data
            status_data = await self._get_json(
                f"{base}/api/v1/status", timeout_seconds=2.5
            )
            if status_data is not None and status_data.get("status") == "online":
                return base, status_data
            return base, None

        if not candidates:
            return None, None
        results = await asyncio.gather(*(_probe_one(b) for b in candidates))
        for base, payload in results:
            if payload is not None:
                return base, payload
        return None, None

    async def async_fetch_session(
        self,
        *,
        preferred_url: str = "",
        preferred_host: str = "",
        preferred_port: int | None = None,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Fetch session info from /api/v1/session (falling back to /api/tokens)."""
        base, _ = await self.async_probe_status(
            preferred_url=preferred_url,
            preferred_host=preferred_host,
            preferred_port=preferred_port,
        )
        if not base:
            return None, None
        data = await self._get_json(f"{base}/api/v1/session", timeout_seconds=6.0)
        if data is not None and ("session_token" in data or "is_logged_in" in data):
            return base, data
        tok_data = await self._get_json(f"{base}/api/tokens", timeout_seconds=6.0)
        if tok_data is not None and "session_token" in tok_data:
            return base, {
                **tok_data,
                "is_logged_in": bool(tok_data.get("session_token")),
            }
        return base, None

    async def async_fetch_portfolio(
        self,
        *,
        preferred_url: str = "",
        preferred_host: str = "",
        preferred_port: int | None = None,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Fetch live portfolio payload from /api/portfolio or /api/v1/data."""
        base, _ = await self.async_probe_status(
            preferred_url=preferred_url,
            preferred_host=preferred_host,
            preferred_port=preferred_port,
        )
        if not base:
            return None, None
        body = await self._get_json(f"{base}/api/portfolio", timeout_seconds=12.0)
        if body is not None and (
            "net_value" in body or "available_cash" in body or "total_net_worth" in body
        ):
            return base, body
        v1 = await self._get_json(f"{base}/api/v1/data", timeout_seconds=12.0)
        if v1 is not None and isinstance(v1.get("data"), dict):
            inner = v1["data"]
            if (
                "net_value" in inner
                or "available_cash" in inner
                or "total_net_worth" in inner
            ):
                return base, inner
        return base, None

    async def async_fetch_qr(
        self,
        *,
        force_refresh: bool = False,
        preferred_url: str = "",
        preferred_host: str = "",
        preferred_port: int | None = None,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Fetch QR login data URI from /api/v1/login/qr on the first reachable add-on."""
        base, _ = await self.async_probe_status(
            preferred_url=preferred_url,
            preferred_host=preferred_host,
            preferred_port=preferred_port,
        )
        if not base:
            return None, None
        flag = "true" if force_refresh else "false"
        data = await self._get_json(
            f"{base}/api/v1/login/qr?refresh={flag}", timeout_seconds=15.0
        )
        return base, data

    async def async_init_login_status(
        self, base_url: str, phone_number: str, pin: str
    ) -> tuple[int, dict[str, Any] | None]:
        """Start Phone+PIN login inside the add-on, preserving HTTP status."""
        return await self._post_json_with_status(
            f"{base_url.rstrip('/')}/api/v1/login/init", {"phone_number": phone_number, "pin": pin}, timeout_seconds=60.0
        )

    async def async_verify_2fa_status(
        self, base_url: str, code: str
    ) -> tuple[int, dict[str, Any] | None]:
        """Submit 2FA code to the add-on, preserving HTTP status."""
        return await self._post_json_with_status(
            f"{base_url.rstrip('/')}/api/v1/login/verify",
            {"code": code},
            timeout_seconds=25.0,
        )

    async def async_init_login(
        self, base_url: str, phone_number: str, pin: str
    ) -> dict[str, Any] | None:
        """Start Phone+PIN login inside the companion add-on's Chromium browser."""
        status, body = await self.async_init_login_status(base_url, phone_number, pin)
        return body if 200 <= status < 400 else None

    async def async_verify_2fa(self, base_url: str, code: str) -> dict[str, Any] | None:
        """Submit 2FA code to the companion add-on's Chromium browser."""
        status, body = await self.async_verify_2fa_status(base_url, code)
        return body if 200 <= status < 400 else None
