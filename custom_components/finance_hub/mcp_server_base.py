"""Home Assistant HTTP view and options helpers for opt-in MCP Streamable HTTP servers."""

from __future__ import annotations

import logging
import math
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .mcp_core import (
    FailedAuthRateLimiter,
    McpServerCore,
    extract_token,
    verify_token,
)

_LOGGER = logging.getLogger(__name__)

CONF_MCP_ENABLED = "mcp_enabled"
CONF_MCP_API_TOKEN = "mcp_api_token"
CONF_MCP_READ_ONLY = "mcp_read_only"
CONF_MCP_ALLOW_TRADING = "mcp_allow_trading"

_REGISTERED_KEY = "faserf_mcp_registered_views"


@dataclass(frozen=True)
class HaMcpConfig:
    """Dynamic runtime configuration for an HA integration MCP endpoint."""

    enabled: bool = False
    api_token: str = ""
    read_only: bool = False


def ensure_ha_mcp_token(options: dict[str, Any]) -> str:
    """Return existing token or generate a new 32-byte URL-safe token when MCP is enabled."""
    existing = str(options.get(CONF_MCP_API_TOKEN) or "").strip()
    if existing:
        return existing
    if options.get(CONF_MCP_ENABLED):
        token = secrets.token_urlsafe(32)
        options[CONF_MCP_API_TOKEN] = token
        return token
    return ""


def build_mcp_options_schema(
    current_options: dict[str, Any],
    *,
    include_trading_toggle: bool = False,
) -> dict[Any, Any]:
    """Return voluptuous schema entries for standardized opt-in MCP OptionsFlow fields."""
    import voluptuous as vol

    schema: dict[Any, Any] = {
        vol.Optional(
            CONF_MCP_ENABLED,
            default=bool(current_options.get(CONF_MCP_ENABLED, False)),
        ): bool,
        vol.Optional(
            CONF_MCP_API_TOKEN,
            default=str(current_options.get(CONF_MCP_API_TOKEN, "")),
        ): str,
        vol.Optional(
            CONF_MCP_READ_ONLY,
            default=bool(current_options.get(CONF_MCP_READ_ONLY, False)),
        ): bool,
    }
    if include_trading_toggle:
        schema[
            vol.Optional(
                CONF_MCP_ALLOW_TRADING,
                default=bool(current_options.get(CONF_MCP_ALLOW_TRADING, False)),
            )
        ] = bool
    return schema


def make_ha_mcp_view(
    domain: str,
    core: McpServerCore,
    config_provider: Callable[[], HaMcpConfig],
) -> Any:
    """Create a HomeAssistantView serving stateless MCP Streamable HTTP at /api/{domain}/mcp.

    Home Assistant's HTTP view base class is imported lazily so this module stays importable
    in lightweight unit tests without HA Core installed.
    """
    from aiohttp import web
    from homeassistant.components.http import HomeAssistantView

    rate_limiter = FailedAuthRateLimiter()

    class HaMcpView(HomeAssistantView):
        """Opt-in MCP Streamable HTTP endpoint for a FaserF Home Assistant integration."""

        url = f"/api/{domain}/mcp"
        name = f"api:{domain}:mcp"
        requires_auth = False

        def _guard(
            self, request: web.Request
        ) -> tuple[HaMcpConfig | None, web.Response | None]:
            cfg = config_provider()
            if not cfg.enabled:
                return None, web.json_response(
                    {
                        "error": "mcp_disabled",
                        "message": "MCP server is disabled (opt-in).",
                    },
                    status=404,
                )
            client_key = str(getattr(request, "remote", None) or "unknown")
            wait = rate_limiter.retry_after(client_key)
            if wait > 0:
                return None, web.json_response(
                    {
                        "error": "too_many_requests",
                        "message": "Too many failed authentication attempts. Retry later.",
                    },
                    status=429,
                    headers={"Retry-After": str(max(1, math.ceil(wait)))},
                )
            provided = extract_token(request.headers, request.query)
            if not verify_token(provided, cfg.api_token):
                backoff = rate_limiter.record_failure(client_key)
                if backoff > 0:
                    return None, web.json_response(
                        {
                            "error": "too_many_requests",
                            "message": "Too many failed authentication attempts. Retry later.",
                        },
                        status=429,
                        headers={"Retry-After": str(max(1, math.ceil(backoff)))},
                    )
                return None, web.json_response(
                    {
                        "error": "unauthorized",
                        "message": "Invalid or missing MCP API token. Pass Authorization: Bearer <token>.",
                    },
                    status=401,
                    headers={"WWW-Authenticate": 'Bearer realm="mcp"'},
                )
            rate_limiter.record_success(client_key)
            return cfg, None

        async def post(self, request: web.Request) -> web.Response:
            cfg, err = self._guard(request)
            if err is not None or cfg is None:
                return err  # type: ignore[return-value]
            try:
                payload = await request.json()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug("Invalid JSON on /api/%s/mcp: %s", domain, exc)
                return web.json_response(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {
                            "code": -32700,
                            "message": "Parse error: invalid JSON",
                        },
                    },
                    status=400,
                )
            result = await core.handle_jsonrpc(payload, read_only=cfg.read_only)
            if result is None:
                return web.Response(status=202)
            session_id = request.headers.get("mcp-session-id") or uuid.uuid4().hex
            return web.json_response(
                result,
                status=200,
                headers={"Mcp-Session-Id": session_id},
            )

        async def get(self, request: web.Request) -> web.Response:
            _cfg, err = self._guard(request)
            if err is not None:
                return err
            return web.json_response(
                {
                    "error": "method_not_allowed",
                    "message": "Stateless Streamable HTTP MCP server accepts POST requests.",
                },
                status=405,
                headers={"Allow": "POST, DELETE"},
            )

        async def delete(self, request: web.Request) -> web.Response:
            _cfg, err = self._guard(request)
            if err is not None:
                return err
            return web.Response(status=204)

    return HaMcpView()


def async_register_ha_mcp_view(
    hass: Any,
    domain: str,
    core: McpServerCore,
    config_provider: Callable[[], HaMcpConfig],
) -> None:
    """Idempotently register the integration's MCP HTTP view once per Home Assistant instance."""
    registered: set[str] = hass.data.setdefault(_REGISTERED_KEY, set())
    if domain in registered:
        return
    view = make_ha_mcp_view(domain, core, config_provider)
    hass.http.register_view(view)
    registered.add(domain)
    _LOGGER.debug("Registered opt-in MCP Streamable HTTP view at /api/%s/mcp", domain)
