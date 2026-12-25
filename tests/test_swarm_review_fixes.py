"""Regression tests for swarm review security, authz, redaction, and bug fixes."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_PWA_AUTH_MODE,
    CONF_RETENTION_DAYS,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
    PWA_AUTH_NONE,
    SERVICE_UPSERT_MANUAL_ACCOUNT,
)
from custom_components.finance_hub.diagnostics import (
    ISSUE_KEYS_TO_REDACT,
    async_get_config_entry_diagnostics,
)
from custom_components.finance_hub.faserf_update.atom import parse_releases_atom
from custom_components.finance_hub.helpers import mask_iban, mask_sensitive_data
from custom_components.finance_hub.mcp_core import (
    FailedAuthRateLimiter,
    McpServerCore,
    extract_token,
)
from custom_components.finance_hub.mcp_tools_banking import register_banking_tools
from custom_components.finance_hub.providers.finanzfluss import FinanzflussClient
from custom_components.finance_hub.providers.moneymanager import _safe_xml_fromstring
from custom_components.finance_hub.traderepublic_addon import (
    TradeRepublicAddonClient,
    is_allowed_addon_url,
    is_supervisor_token_target,
)
from custom_components.finance_hub.traderepublic_coordinator import (
    TradeRepublicNativeCoordinator,
)
from custom_components.finance_hub.ws_api import async_setup_ws_api
from custom_components.finance_hub.ws_moneymanager import async_register_moneymanager_ws
from custom_components.finance_hub.ws_options import async_register_options_ws
from custom_components.finance_hub.ws_traderepublic import async_register_tr_ws
from tests.conftest import MockUpdateFailed


class _AdminTrackingWS:
    """Fake websocket_api registry recording whether require_admin wrapped each command."""

    ActiveConnection = object

    def __init__(self) -> None:
        self.commands: dict[str, object] = {}
        self.admin_required: set[str] = set()

    def websocket_command(self, schema):
        cmd_type = schema["type"]

        def _dec(fn):
            fn._ws_type = cmd_type
            return fn

        return _dec

    def require_admin(self, fn):
        fn._requires_admin = True
        return fn

    def async_response(self, fn):
        return fn

    def async_register_command(self, _hass, fn) -> None:
        self.commands[fn._ws_type] = fn
        if getattr(fn, "_requires_admin", False):
            self.admin_required.add(fn._ws_type)


class _FakeConn:
    def __init__(self) -> None:
        self.results: list[tuple[int, object]] = []
        self.errors: list[tuple[int, str, str]] = []

    def send_result(self, msg_id: int, payload: object = None) -> None:
        self.results.append((msg_id, payload))

    def send_error(self, msg_id: int, code: str, message: str) -> None:
        self.errors.append((msg_id, code, message))


class _FakeResp:
    def __init__(self, status: int, data: object = None) -> None:
        self.status = status
        self._data = data

    async def json(self, content_type=None):
        return self._data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args) -> bool:
        return False


def test_traderepublic_addon_url_allowlist_and_supervisor_token_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """External/metadata/non-HTTP URLs are rejected and never receive SUPERVISOR_TOKEN."""
    monkeypatch.setenv("SUPERVISOR_TOKEN", "super-secret-sv-token")

    assert is_allowed_addon_url("http://supervisor/core/api") is True
    assert is_allowed_addon_url("http://edfe50eb-traderepublic:8095") is True
    assert is_allowed_addon_url("http://127.0.0.1:8095") is True

    for bad_url in (
        "http://evil.example.com:8095",
        "https://attacker.tld/steal",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://user:pass@127.0.0.1:8095",
        "file:///etc/passwd",
        "ftp://127.0.0.1:8095",
    ):
        assert is_allowed_addon_url(bad_url) is False, bad_url
        assert is_supervisor_token_target(bad_url) is False, bad_url

    client = TradeRepublicAddonClient(
        addon_url="http://custom-configured.local:8095",
        addon_token="",
    )
    assert "Authorization" in client._build_headers("http://supervisor/addons")
    assert "Authorization" in client._build_headers("http://127.0.0.1:8095/api/health")
    assert client._build_headers("http://evil.example.com/steal") == {}
    assert client._build_headers("http://169.254.169.254/latest/meta-data/") == {}
    assert client._build_headers("http://custom-configured.local:8095/api/health") == {}

    urls = client.get_candidate_urls(preferred_url="http://evil.example.com:8095")
    assert all("evil.example.com" not in u for u in urls)


@pytest.mark.asyncio
async def test_ws_tr_qr_code_rejects_untrusted_addon_url(mock_hass) -> None:
    """finance_hub/tr_qr_code rejects arbitrary caller-supplied addon_url."""
    ws = _AdminTrackingWS()
    async_register_tr_ws(mock_hass, ws)
    conn = _FakeConn()
    mock_hass.data[DOMAIN] = {}

    await ws.commands["finance_hub/tr_qr_code"](
        mock_hass,
        conn,
        {"id": 1, "addon_url": "http://169.254.169.254/latest/meta-data/"},
    )
    assert conn.errors[-1][1] == "invalid_url"

    await ws.commands["finance_hub/tr_qr_code"](
        mock_hass,
        conn,
        {"id": 2, "addon_url": "https://evil.example.com/hook"},
    )
    assert conn.errors[-1][1] == "invalid_url"


@pytest.mark.asyncio
async def test_ws_require_admin_and_options_allowlist(mock_hass) -> None:
    """Mutating/sensitive WS handlers enforce require_admin and options allowlist."""
    ws_mm = _AdminTrackingWS()
    async_register_moneymanager_ws(mock_hass, ws_mm)
    for cmd in (
        "finance_hub/set_position_tag",
        "finance_hub/set_goal",
        "finance_hub/delete_goal",
        "finance_hub/mark_tx_reviewed",
    ):
        assert cmd in ws_mm.admin_required, f"{cmd} missing require_admin"

    ws_opt = _AdminTrackingWS()
    async_register_options_ws(mock_hass, ws_opt)
    assert "finance_hub/get_all_options" in ws_opt.admin_required
    assert "finance_hub/update_entry_options" in ws_opt.admin_required

    ws_main = _AdminTrackingWS()
    with patch("homeassistant.components.websocket_api", ws_main):
        async_setup_ws_api(mock_hass)
    assert "finance_hub/sync_now" in ws_main.admin_required

    hub_entry = SimpleNamespace(
        entry_id="hub_1",
        domain=DOMAIN,
        title="Hub",
        disabled_by=None,
        data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_HUB},
        options={CONF_RETENTION_DAYS: 30},
    )
    mock_hass.config_entries.async_get_entry = MagicMock(return_value=hub_entry)
    mock_hass.config_entries.async_update_entry = MagicMock()
    conn = _FakeConn()

    for bad_key in ("mcp_api_token", "mcp_enabled", "mcp_allow_trading", "rogue_key"):
        await ws_opt.commands["finance_hub/update_entry_options"](
            mock_hass,
            conn,
            {"id": 10, "entry_id": "hub_1", "options": {bad_key: "x"}},
        )
        assert conn.errors[-1][1] == "invalid_option"

    await ws_opt.commands["finance_hub/update_entry_options"](
        mock_hass,
        conn,
        {
            "id": 11,
            "entry_id": "hub_1",
            "options": {CONF_PWA_AUTH_MODE: PWA_AUTH_NONE},
        },
    )
    assert conn.errors[-1][1] == "auth_downgrade_blocked"
    mock_hass.config_entries.async_update_entry.assert_not_called()


@pytest.mark.asyncio
async def test_diagnostics_and_mask_sensitive_data_redaction(
    mock_hass, mock_config_entry
) -> None:
    """New credential/PII keys and ISSUE_KEYS_TO_REDACT are redacted safely."""
    sample = {
        "phone": "+49170111222",
        "account": "DE123456",
        "mcp_api_token": "mcp-secret",
        "tr_addon_token": "tr-addon-sec",
        "addon_token": "addon-sec",
        "tr_device_id": "dev-123",
        "device_id": "dev-456",
        "private_key_pem": "-----BEGIN PRIVATE KEY-----",
        "cookie": "sid=abc",
        "authorization": "Bearer xyz",
        "bearer": "xyz",
        "iban": "DE89370501980000012345",
        "balance": 42.5,
    }
    redacted = mask_sensitive_data(sample, extra_sensitive_keys=ISSUE_KEYS_TO_REDACT)
    for k in (
        "phone",
        "account",
        "mcp_api_token",
        "tr_addon_token",
        "addon_token",
        "tr_device_id",
        "device_id",
        "private_key_pem",
        "cookie",
        "authorization",
        "bearer",
    ):
        assert redacted[k] == "***REDACTED***", f"{k} was not redacted"
    assert redacted["iban"] == mask_iban("DE89370501980000012345")
    assert redacted["balance"] == 42.5

    coord = SimpleNamespace(data=sample, last_update=None, last_update_success=True)
    mock_hass.data[DOMAIN] = {mock_config_entry.entry_id: coord}
    diag = await async_get_config_entry_diagnostics(mock_hass, mock_config_entry)
    assert diag["coordinator_data"]["mcp_api_token"] == "***REDACTED***"
    assert diag["coordinator_data"]["phone"] == "***REDACTED***"


def test_safe_xml_rejects_dtd_and_entity() -> None:
    """XML parsers reject DTD/ENTITY expansion payloads."""
    evil = '<!DOCTYPE foo [<!ENTITY lol "lol">]><root><row>&lol;</row></root>'
    with pytest.raises(ValueError, match="Unsafe XML"):
        _safe_xml_fromstring(evil)
    assert parse_releases_atom(evil) == []


@pytest.mark.asyncio
async def test_mcp_rate_limiter_deprecation_and_upsert_allowlist(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """MCP auth rate-limits brute force, warns on ?token=, and filters _upsert_account args."""
    limiter = FailedAuthRateLimiter(max_attempts=3, base_backoff_seconds=5.0)
    assert limiter.record_failure("1.2.3.4") == 0.0
    assert limiter.record_failure("1.2.3.4") == 0.0
    wait = limiter.record_failure("1.2.3.4")
    assert wait >= 5.0
    assert limiter.retry_after("1.2.3.4") > 0.0
    limiter.record_success("1.2.3.4")
    assert limiter.retry_after("1.2.3.4") == 0.0

    with caplog.at_level(logging.WARNING):
        tok = extract_token({}, {"token": "legacy-tok"})
    assert tok == "legacy-tok"
    assert any("deprecated" in r.message for r in caplog.records)

    core = McpServerCore("test", "1.0")
    hass = MagicMock()
    hass.services.async_call = AsyncMock()
    register_banking_tools(core, hass)
    res = await core.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "finance_upsert_manual_account",
                "arguments": {
                    "account_id": "cash1",
                    "name": "Cash",
                    "balance": 100.0,
                    "unexpected_evil_key": "injected",
                },
            },
        }
    )
    assert res["result"]["isError"] is False  # type: ignore[index]
    called_payload = hass.services.async_call.await_args.args[2]
    assert called_payload == {"account_id": "cash1", "name": "Cash", "balance": 100.0}
    assert called_payload is not None
    assert DOMAIN in hass.services.async_call.await_args.args[0]
    assert hass.services.async_call.await_args.args[1] == SERVICE_UPSERT_MANUAL_ACCOUNT


@pytest.mark.asyncio
async def test_finanzfluss_429_and_5xx_raise_update_failed() -> None:
    """Finanzfluss HTTP 429 and 5xx must raise UpdateFailed instead of returning None."""
    for status in (429, 500, 503):
        session = MagicMock()
        session.get = MagicMock(return_value=_FakeResp(status))
        client = FinanzflussClient(session)
        with pytest.raises(MockUpdateFailed):
            await client._get("/v4/accounts", "tok")


def test_traderepublic_coordinator_psd2_dict_accounts_fallback(mock_hass) -> None:
    """_try_psd2_fallback supports dict-shaped accounts and zero total_balance."""
    tr_entry = MagicMock(
        entry_id="tr_entry",
        title="Trade Republic",
        data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE, "phone_number": "+49"},
        options={},
    )
    eb_entry = MagicMock(
        entry_id="eb_entry",
        title="Trade Republic PSD2",
        data={CONF_CONNECTION_TYPE: "enable_banking"},
        options={},
    )
    eb_coord = SimpleNamespace(
        data={
            "accounts": {
                "a1": {"balance": 1200.5},
                "a2": {"balance": 299.5},
            }
        }
    )
    mock_hass.config_entries.async_entries = MagicMock(
        return_value=[tr_entry, eb_entry]
    )
    mock_hass.data[DOMAIN] = {"eb_entry": eb_coord}

    coord = object.__new__(TradeRepublicNativeCoordinator)
    coord.hass = mock_hass
    coord.config_entry = tr_entry
    coord.data = {"total_depot": 5000.0}
    fallback = coord._try_psd2_fallback()
    assert fallback is not None
    assert fallback["total_cash"] == 1500.0
    assert fallback["total_net_worth"] == 6500.0
    assert fallback["psd2_fallback"] is True

    # Explicit 0.0 total_balance must be respected (not replaced by account sum)
    eb_coord.data["total_balance"] = 0.0
    fallback_zero = coord._try_psd2_fallback()
    assert fallback_zero is not None
    assert fallback_zero["total_cash"] == 0.0
