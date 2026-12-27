"""Security & universal config-flow regression tests for Finance & Banking Hub."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.finance_hub.analytics import categorize_transaction
from custom_components.finance_hub.config_flow import FinTSConfigFlow
from custom_components.finance_hub.const import (
    CONF_LOGIN,
    CONF_MARIADB_PASSWORD,
    CONF_PIN,
    DOMAIN,
)
from custom_components.finance_hub.enable_banking import JWT_TTL_SECONDS
from custom_components.finance_hub.enable_banking_flow import (
    _extract_auth_code_and_state,
    _is_safe_redirect_url,
)
from custom_components.finance_hub.fints_banks import (
    extract_blz_from_iban,
    get_bank_login_hint,
    parse_aqbanking_de_archive,
)
from custom_components.finance_hub.helpers import (
    mask_iban,
    mask_login,
    mask_phone,
    mask_sensitive_data,
)
from custom_components.finance_hub.providers.trading212 import Trading212Client
from custom_components.finance_hub.xray import _ISIN_RE


def test_mariadb_password_constant_and_redaction() -> None:
    """CONF_MARIADB_PASSWORD must be mariadb_password and redacted along with all broker secrets."""
    assert CONF_MARIADB_PASSWORD == "mariadb_password"
    payload = {
        CONF_PIN: "12345",
        CONF_LOGIN: "user1234",
        CONF_MARIADB_PASSWORD: "db-secret",
        "phone_number": "+491701234567",
        "session_token": "tr-sess",
        "refresh_token": "tr-ref",
        "api_key": "t212-key",
        "api_secret": "t212-sec",
        "api_key_id": "alp-id",
        "api_secret_key": "alp-sec",
        "email": "user@example.com",
        "eb_private_key": "-----BEGIN " + "PRIVATE KEY-----",
        "eb_session_id": "eb-sess-1",
        "iban": "DE89500105175407324931",
    }
    scrubbed = mask_sensitive_data(payload)
    for key in (
        CONF_PIN,
        CONF_LOGIN,
        CONF_MARIADB_PASSWORD,
        "phone_number",
        "session_token",
        "refresh_token",
        "api_key",
        "api_secret",
        "api_key_id",
        "api_secret_key",
        "email",
        "eb_private_key",
        "eb_session_id",
    ):
        assert scrubbed[key] == "***REDACTED***", f"{key} was not redacted"
    assert scrubbed["iban"] == mask_iban("DE89500105175407324931")
    assert "50010517" not in scrubbed["iban"]


def test_mask_login_and_phone() -> None:
    """Login and phone masking hide middle characters."""
    assert mask_login("1234567890") == "12******90"
    assert mask_login("abc") == "****"
    assert mask_phone("+491701234567").startswith("+49")
    assert mask_phone("+491701234567").endswith("67")
    assert "17012345" not in mask_phone("+491701234567")


def test_https_and_redirect_url_validation() -> None:
    """FinTS server URL requires https://; Enable Banking redirect URL allows https or localhost."""
    assert FinTSConfigFlow._is_valid_https_url("https://fints.ing-diba.de/fints/")
    assert not FinTSConfigFlow._is_valid_https_url("http://fints.ing-diba.de/fints/")
    assert not FinTSConfigFlow._is_valid_https_url("ftp://fints.ing-diba.de/")
    assert _is_safe_redirect_url("https://enablebanking.com/")
    assert _is_safe_redirect_url("http://localhost:8123/callback")
    assert _is_safe_redirect_url("http://127.0.0.1:8123/callback")
    assert not _is_safe_redirect_url("http://evil.example.com/callback")


def test_oauth_code_and_state_extraction() -> None:
    """Callback URL parsing extracts both OAuth code and state."""
    code, state = _extract_auth_code_and_state(
        "https://enablebanking.com/?code=abc123&state=xyz789"
    )
    assert code == "abc123"
    assert state == "xyz789"
    raw_code, raw_state = _extract_auth_code_and_state("plain_code")
    assert raw_code == "plain_code"
    assert raw_state is None


def test_enable_banking_jwt_short_ttl() -> None:
    """Per-request Enable Banking JWTs must be short-lived (300s)."""
    assert JWT_TTL_SECONDS == 300


def test_redos_rule_guard() -> None:
    """Catastrophic backtracking regex patterns must not hang categorize_transaction."""
    evil_rules = [{"pattern": "(a+)+$", "category": "Evil"}]
    tx = {"applicant_name": "a" * 60 + "!", "purpose": "", "amount": -10.0}
    cat = categorize_transaction(tx, custom_rules=evil_rules)
    assert cat == "Other"


def test_isin_strict_regex() -> None:
    """X-Ray ISIN regex rejects query-injection characters."""
    assert _ISIN_RE.match("IE00BK5BQT80")
    assert not _ISIN_RE.match("IE00BK5B&x=1")
    assert not _ISIN_RE.match("DE12345")


def test_iban_and_blz_auto_detection() -> None:
    """Universal search extracts 8-digit BLZ from German IBANs and provides bank login hints."""
    assert extract_blz_from_iban("DE89 5001 0517 5407 3249 31") == "50010517"
    assert extract_blz_from_iban("12030000") == "12030000"
    assert extract_blz_from_iban("ING") is None
    assert "Zugangsnummer" in get_bank_login_hint("50010517", "ING-DiBa", "")
    assert "VR-NetKey" in get_bank_login_hint(
        "", "Volksbank", "https://fints1.atruvia.de"
    )


def test_aqbanking_archive_read_cap() -> None:
    """AqBanking tar parser extracts valid HTTPS FinTS entries safely."""
    buf = io.BytesIO()
    sample = b'bankId="50010517"\nbankName="ING-DiBa"\ntype="HBCI"\naddress="https://fints.ing-diba.de/fints/"\n}\n'
    with tarfile.open(fileobj=buf, mode="w:bz2") as tar:
        info = tarfile.TarInfo("de/banks.data")
        info.size = len(sample)
        tar.addfile(info, io.BytesIO(sample))
    parsed = parse_aqbanking_de_archive(buf.getvalue())
    assert "50010517" in parsed
    assert parsed["50010517"].server == "https://fints.ing-diba.de/fints/"


@pytest.mark.asyncio
async def test_trading212_live_cancel_requires_confirm_live() -> None:
    """Trading 212 live order cancellation must require confirm_live=True."""
    session = MagicMock()
    client = Trading212Client(session, "k", "s", env="live")
    with pytest.raises(HomeAssistantError, match="confirm_live"):
        await client.cancel_order("ord_1")
    with pytest.raises(HomeAssistantError, match="confirm_live"):
        await client.cancel_all_orders()


@pytest.mark.asyncio
async def test_import_transactions_blocks_disallowed_file_path(tmp_path: Path) -> None:
    """import_transactions must reject paths outside HA allowlist_external_dirs."""
    from custom_components.finance_hub.services import async_setup_services

    secret_file = tmp_path / "secret.json"
    secret_file.write_text('{"pin": "99999"}', encoding="utf-8")

    handlers: dict[str, object] = {}
    hass = MagicMock()
    hass.services.has_service.return_value = False
    hass.services.async_register.side_effect = lambda domain, svc, fn, **kw: (
        handlers.__setitem__(svc, fn)
    )
    hass.config.is_allowed_path.return_value = False

    async def _exec(fn, *args):
        return fn(*args)

    hass.async_add_executor_job = AsyncMock(side_effect=_exec)
    hub = MagicMock()
    hub.history_store.async_load = AsyncMock()
    hass.data = {DOMAIN: {"_hub_coordinator": hub}}

    await async_setup_services(hass)
    handler = handlers["import_transactions"]
    call = MagicMock()
    call.data = {
        "account_id": "test",
        "source_type": "json",
        "file_path": str(secret_file),
    }
    with pytest.raises(HomeAssistantError, match="allowlist_external_dirs"):
        await handler(call)  # type: ignore[operator]


def test_config_flow_exposes_all_provider_steps() -> None:
    """FinTSConfigFlow must inherit ProvidersFlowMixin for Trading 212, Alpaca, and Finanzfluss."""
    flow = FinTSConfigFlow()
    assert hasattr(flow, "async_step_trading212")
    assert hasattr(flow, "async_step_alpaca")
    assert hasattr(flow, "async_step_finanzfluss")
