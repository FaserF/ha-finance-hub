"""Coverage tests for enable_banking.py and enable_banking_flow.py."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.finance_hub import enable_banking as eb
from custom_components.finance_hub import enable_banking_flow as ebf
from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_EB_APP_ID,
    CONF_EB_ASPSP_NAME,
    CONF_EB_COUNTRY,
    CONF_EB_PRIVATE_KEY,
    CONF_EB_REDIRECT_URL,
    CONNECTION_TYPE_ENABLE_BANKING,
)
from tests.ha_test_mocks import MockConfigFlow

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PEM = _KEY.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption(),
).decode("utf-8")
_PUB_PEM = _KEY.public_key().public_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PublicFormat.SubjectPublicKeyInfo,
)
_APP_ID = "12345678-1234-1234-1234-1234567890ab"


def _resp_cm(
    status: int, payload: Any, headers: dict[str, str] | None = None
) -> MagicMock:
    resp = MagicMock()
    resp.status = status
    resp.headers = headers or {}
    resp.json = AsyncMock(return_value=payload)
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=resp)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


class _FlowHarness(ebf.EnableBankingFlowMixin, MockConfigFlow):
    def __init__(
        self, hass: Any, *, reauth_entry: Any = None, preset_bank: str = ""
    ) -> None:
        super().__init__()
        self.hass = hass
        self._reauth_entry = reauth_entry
        self._eb_preset_bank = preset_bank
        self._eb_preset_country = ""
        self._eb_data = {}
        self._eb_aspsps = []
        self._eb_auth_url = ""


def test_enable_banking_pure_helpers() -> None:
    assert (
        eb.normalize_psd2_product_name("Max Mustermann", "ING", "max mustermann")
        == "ING Account"
    )
    assert eb.normalize_psd2_product_name("", "", "") == "Account"
    assert eb.normalize_psd2_product_name("CACC") == "Checking Account"
    assert eb.normalize_psd2_product_name("SUPER_COOL_ACC") == "Super Cool Acc"
    assert eb.normalize_psd2_product_name("Girokonto") == "Girokonto"

    token = eb.mint_enable_banking_jwt(_PEM, _APP_ID)
    decoded = jwt.decode(
        token, _PUB_PEM, algorithms=["RS256"], audience="api.enablebanking.com"
    )
    assert decoded["iss"] == "enablebanking.com"
    assert jwt.get_unverified_header(token)["kid"] == _APP_ID

    assert eb.select_preferred_balance([]) is None
    sel1 = eb.select_preferred_balance(
        [{"balance_type": "OPBD", "v": 1}, {"balance_type": "CLBD", "v": 2}]
    )
    assert sel1 is not None and sel1["v"] == 2
    sel2 = eb.select_preferred_balance(
        [{"balance_type": "CLBD"}, {"balance_type": "ITAV"}]
    )
    assert sel2 is not None and sel2["balance_type"] == "ITAV"
    sel3 = eb.select_preferred_balance([{"balance_type": "OTHER", "v": 9}])
    assert sel3 is not None and sel3["v"] == 9

    assert eb._compute_days_remaining(None) is None
    assert eb._compute_days_remaining("not-a-date") is None
    future_naive = (
        (datetime.now(UTC) + timedelta(days=5)).replace(tzinfo=None).isoformat()
    )
    days = eb._compute_days_remaining(future_naive)
    assert days is not None and days >= 4
    past_z = (datetime.now(UTC) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert eb._compute_days_remaining(past_z) == 0


@pytest.mark.asyncio
async def test_client_request_errors_and_basic_endpoints(mock_hass: MagicMock) -> None:
    client = eb.EnableBankingClient(mock_hass, _APP_ID, _PEM, "ING", "DE")
    session = MagicMock()
    with patch.object(eb, "async_get_clientsession", return_value=session):
        session.request.return_value = _resp_cm(429, {}, {"Retry-After": "10"})
        with pytest.raises(UpdateFailed, match="rate limit"):
            await client.async_get_aspsps("DE")

        session.request.return_value = _resp_cm(401, {"message": "bad jwt"})
        with pytest.raises(ConfigEntryAuthFailed, match="bad jwt"):
            await client.async_get_aspsps("DE")

        session.request.return_value = _resp_cm(403, "raw")
        with pytest.raises(ConfigEntryAuthFailed, match="HTTP 403"):
            await client.async_get_aspsps("DE")

        session.request.return_value = _resp_cm(500, {"message": "err"})
        with pytest.raises(UpdateFailed, match="500"):
            await client.async_get_aspsps("DE")

        session.request.return_value = _resp_cm(502, "bad")
        with pytest.raises(UpdateFailed, match="HTTP 502"):
            await client.async_get_aspsps("DE")

        session.request.side_effect = RuntimeError("timeout")
        with pytest.raises(UpdateFailed, match="connection failed"):
            await client.async_get_aspsps(None)

        session.request.side_effect = None
        session.request.return_value = _resp_cm(
            200, {"aspsps": [{"name": "ING"}, "bad", {}]}
        )
        assert await client.async_get_aspsps("de") == [{"name": "ING"}]

        session.request.return_value = _resp_cm(200, {})
        with pytest.raises(UpdateFailed, match="redirect URL"):
            await client.async_start_auth("https://cb", "st")
        session.request.return_value = _resp_cm(200, {"url": "https://bank/auth"})
        assert await client.async_start_auth("https://cb", "st") == "https://bank/auth"

        session.request.return_value = _resp_cm(200, {})
        with pytest.raises(UpdateFailed, match="session_id"):
            await client.async_create_session("code")
        session.request.return_value = _resp_cm(
            200, {"session_id": "s1", "access": {"valid_until": "2027-01-01T00:00:00Z"}}
        )
        sess = await client.async_create_session(" code ")
        assert sess["session_id"] == "s1" and client.session_id == "s1"


@pytest.mark.asyncio
async def test_client_transactions_and_fetch_all_data(mock_hass: MagicMock) -> None:
    client = eb.EnableBankingClient(
        mock_hass, _APP_ID, _PEM, "ING", "DE", session_id="s1"
    )
    with patch.object(
        client,
        "_request",
        new=AsyncMock(
            side_effect=[
                {
                    "transactions": [
                        {
                            "entry_reference": "tx1",
                            "transaction_amount": {
                                "amount": "12.50",
                                "currency": "EUR",
                            },
                            "credit_debit_indicator": "DBIT",
                            "booking_date": "2026-01-01",
                            "remittance_information": ["REWE", "Shop"],
                            "creditor": {"name": "REWE"},
                        }
                    ],
                    "continuation_key": "next",
                },
                {
                    "transactions": [
                        {
                            "transaction_id": "tx2",
                            "transaction_amount": {"amount": "50.00"},
                            "credit_debit_indicator": "CRDT",
                            "value_date": "2026-01-02",
                            "remittance_information": "Refund",
                            "debtor": {"name": "Shop"},
                        }
                    ]
                },
            ]
        ),
    ):
        txs = await client.async_get_transactions(
            "u1", date(2026, 1, 1), date(2026, 1, 3), tx_status="BOOK"
        )
    assert [t["tx_id"] for t in txs] == ["tx2", "tx1"]
    assert txs[1]["amount"] == -12.5 and txs[1]["purpose"] == "REWE Shop"

    client_no_sess = eb.EnableBankingClient(mock_hass, _APP_ID, _PEM, "ING", "DE")
    with pytest.raises(ConfigEntryAuthFailed, match="missing"):
        await client_no_sess.async_fetch_all_data()

    future = (datetime.now(UTC) + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    past = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with patch.object(client, "_request", new=AsyncMock(return_value="bad")):
        with pytest.raises(UpdateFailed):
            await client.async_fetch_all_data()
    with patch.object(
        client, "_request", new=AsyncMock(return_value={"status": "REVOKED"})
    ):
        with pytest.raises(ConfigEntryAuthFailed, match="revoked"):
            await client.async_fetch_all_data()
    with patch.object(
        client,
        "_request",
        new=AsyncMock(return_value={"access": {"valid_until": past}}),
    ):
        with pytest.raises(ConfigEntryAuthFailed, match="expired"):
            await client.async_fetch_all_data()

    async def fake_req(method: str, path: str, **kwargs: Any) -> Any:
        if path == "/sessions/s1":
            return {
                "access": {"valid_until": future},
                "accounts": ["u1", {"uid": "u2", "account_id": {}}, {"no_uid": 1}, 123],
            }
        if path == "/accounts/u1/details":
            return {"product": "CACC", "account_id": {"iban": "DE1"}}
        if path == "/accounts/u2/details":
            return {
                "product": "SVGS",
                "account_id": {"other": {"identification": "ID2"}},
            }
        if path == "/accounts/u1/balances":
            return {
                "balances": [
                    {
                        "balance_type": "ITAV",
                        "balance_amount": {"amount": "100.5", "currency": "EUR"},
                    }
                ]
            }
        if path == "/accounts/u2/balances":
            return {
                "balances": [
                    {
                        "balance_type": "CLBD",
                        "balance_amount": {"amount": "50.0", "currency": "EUR"},
                    }
                ]
            }
        if "/transactions" in path:
            raise RuntimeError("tx unavailable")
        return {}

    client.fetch_transactions = True
    with patch.object(client, "_request", side_effect=fake_req):
        out = await client.async_fetch_all_data()
    assert out["total_balance"] == 150.5
    assert out["accounts"]["DE1"]["product_name"] == "Checking Account"
    assert out["accounts"]["ID2"]["product_name"] == "Savings Account"
    assert out["accounts"]["DE1"]["transactions"] == []

    async def fake_req_tx_non_dict(method: str, path: str, **kwargs: Any) -> Any:
        return "not-a-dict"

    with patch.object(client, "_request", side_effect=fake_req_tx_non_dict):
        assert (
            await client.async_get_transactions(
                "u1", date(2026, 1, 1), date(2026, 1, 2)
            )
            == []
        )


@pytest.mark.asyncio
async def test_eb_flow_credentials_and_presets(
    mock_hass: MagicMock, tmp_path: Path
) -> None:
    existing = MagicMock()
    existing.data = {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_ENABLE_BANKING,
        CONF_EB_APP_ID: _APP_ID,
        CONF_EB_PRIVATE_KEY: _PEM,
        CONF_EB_COUNTRY: "DE",
        CONF_EB_REDIRECT_URL: "https://enablebanking.com/",
    }
    mock_hass.config_entries.async_entries.return_value = [existing]
    flow = _FlowHarness(mock_hass, preset_bank="DKB")
    assert (await flow.async_step_eb_credentials())["step_id"] == "eb_credentials"

    # Validation errors
    res1 = await flow.async_step_eb_credentials(
        {
            CONF_EB_APP_ID: _APP_ID,
            CONF_EB_PRIVATE_KEY: "bad",
            "reuse_existing_key": False,
        }
    )
    assert res1["errors"] is not None and res1["errors"]["base"] == "invalid_key"
    res2 = await flow.async_step_eb_credentials(
        {CONF_EB_APP_ID: "", CONF_EB_PRIVATE_KEY: _PEM}
    )
    assert res2["errors"] is not None and res2["errors"]["base"] == "missing_app_id"
    res3 = await flow.async_step_eb_credentials(
        {
            CONF_EB_APP_ID: _APP_ID,
            CONF_EB_PRIVATE_KEY: _PEM,
            CONF_EB_REDIRECT_URL: "http://evil.com",
        }
    )
    assert (
        res3["errors"] is not None and res3["errors"]["base"] == "invalid_redirect_url"
    )

    # Discovery errors & sandbox guard
    probe = MagicMock()
    with patch.object(ebf, "EnableBankingClient", return_value=probe):
        probe.async_get_aspsps = AsyncMock(side_effect=ConfigEntryAuthFailed("no"))
        err1 = await flow.async_step_eb_credentials(
            {CONF_EB_APP_ID: _APP_ID, CONF_EB_PRIVATE_KEY: _PEM}
        )
        assert err1["errors"] is not None and err1["errors"]["base"] == "invalid_auth"
        probe.async_get_aspsps = AsyncMock(side_effect=UpdateFailed("down"))
        err2 = await flow.async_step_eb_credentials(
            {CONF_EB_APP_ID: _APP_ID, CONF_EB_PRIVATE_KEY: _PEM}
        )
        assert err2["errors"] is not None and err2["errors"]["base"] == "cannot_connect"
        probe.async_get_aspsps = AsyncMock(side_effect=RuntimeError("boom"))
        err3 = await flow.async_step_eb_credentials(
            {CONF_EB_APP_ID: _APP_ID, CONF_EB_PRIVATE_KEY: _PEM}
        )
        assert err3["errors"] is not None and err3["errors"]["base"] == "unknown"
        probe.async_get_aspsps = AsyncMock(
            return_value=[{"name": "Mock ASPSP", "country": "DE"}]
        )
        err4 = await flow.async_step_eb_credentials(
            {CONF_EB_APP_ID: _APP_ID, CONF_EB_PRIVATE_KEY: _PEM}
        )
        assert (
            err4["errors"] is not None and err4["errors"]["base"] == "sandbox_no_bank"
        )

        # File upload + UUID filename + global fallback preset match
        pem_file = tmp_path / f"{_APP_ID}.pem"
        pem_file.write_text(_PEM, encoding="utf-8")

        @contextmanager
        def fake_upload(_hass: Any, _uid: str) -> Any:
            yield pem_file

        probe.async_get_aspsps = AsyncMock(
            side_effect=[
                [{"name": "Other", "country": "DE"}],
                [{"name": "DKB", "country": "AT"}, {"name": "DKB", "country": "DE"}],
            ]
        )
        probe.async_start_auth = AsyncMock(return_value="https://dkb/auth")
        with patch.object(ebf, "process_uploaded_file", side_effect=fake_upload):
            res = await flow.async_step_eb_credentials({"eb_key_file": "up1"})
        assert res["step_id"] == "eb_authorize"
        assert flow._eb_data[CONF_EB_ASPSP_NAME] == "DKB"
        assert flow._eb_data[CONF_EB_COUNTRY] == "DE"

        # Reuse existing key + preset no match + sandbox warning -> bank selection form
        flow._eb_preset_bank = "NonExistent"
        probe.async_get_aspsps = AsyncMock(
            side_effect=[[{"name": "ING", "country": "DE"}], UpdateFailed("x")]
        )
        res = await flow.async_step_eb_credentials(
            {CONF_EB_APP_ID: _APP_ID, "reuse_existing_key": True}
        )
        assert res["step_id"] == "eb_select_bank"
        mock_hass.config_entries.async_entries.return_value = []
        assert flow._existing_eb_entry() is None


@pytest.mark.asyncio
async def test_eb_flow_select_bank_and_authorize(mock_hass: MagicMock) -> None:
    mock_hass.config_entries.async_entries.return_value = []
    mock_hass.config_entries.async_reload = AsyncMock()
    flow = _FlowHarness(mock_hass)
    flow._eb_data = {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_ENABLE_BANKING,
        CONF_EB_APP_ID: _APP_ID,
        CONF_EB_PRIVATE_KEY: _PEM,
        CONF_EB_COUNTRY: "DE",
        CONF_EB_REDIRECT_URL: "https://enablebanking.com/",
    }
    flow._eb_aspsps = [{"name": "ING", "country": "DE"}]

    client = MagicMock()
    client.valid_until = "2027-01-01"
    with patch.object(ebf, "EnableBankingClient", return_value=client):
        assert (await flow.async_step_eb_select_bank())["step_id"] == "eb_select_bank"

        client.async_start_auth = AsyncMock(side_effect=ConfigEntryAuthFailed("bad"))
        res = await flow.async_step_eb_select_bank({CONF_EB_ASPSP_NAME: "ING::DE"})
        assert res["errors"] is not None and res["errors"]["base"] == "invalid_auth"

        client.async_start_auth = AsyncMock(side_effect=UpdateFailed("down"))
        res = await flow.async_step_eb_select_bank({CONF_EB_ASPSP_NAME: "DKB (AT)"})
        assert res["errors"] is not None and res["errors"]["base"] == "cannot_connect"
        assert flow._eb_data[CONF_EB_ASPSP_NAME] == "DKB"
        assert flow._eb_data[CONF_EB_COUNTRY] == "AT"

        client.async_start_auth = AsyncMock(return_value="https://bank/auth")
        res = await flow.async_step_eb_select_bank({CONF_EB_ASPSP_NAME: "GLS"})
        assert res["step_id"] == "eb_authorize"

        assert (await flow.async_step_eb_authorize())["step_id"] == "eb_authorize"
        assert (await flow.async_step_eb_authorize({"auth_code": "   "}))[
            "step_id"
        ] == "eb_authorize"
        res = await flow.async_step_eb_authorize(
            {"auth_code": "https://cb/?code=x&state=wrong"}
        )
        assert res["errors"] is not None and res["errors"]["base"] == "invalid_auth"

        client.async_create_session = AsyncMock(
            side_effect=ConfigEntryAuthFailed("bad")
        )
        e_auth = await flow.async_step_eb_authorize({"auth_code": "code1"})
        assert e_auth["errors"] is not None and e_auth["errors"]["base"] == "invalid_auth"
        client.async_create_session = AsyncMock(side_effect=UpdateFailed("down"))
        e_conn = await flow.async_step_eb_authorize({"auth_code": "code1"})
        assert (
            e_conn["errors"] is not None and e_conn["errors"]["base"] == "cannot_connect"
        )

        client.async_create_session = AsyncMock(return_value={"session_id": "sess-new"})
        res = await flow.async_step_eb_authorize(
            {"auth_code": f"https://cb/?code=ok&state={flow._eb_oauth_state}"}
        )
        assert res["type"] == "create_entry"
        assert res["title"] == "GLS"

        # Reauth path
        reauth_entry = MagicMock(entry_id="re1")
        flow._reauth_entry = reauth_entry
        res = await flow.async_step_eb_authorize({"auth_code": "code2"})
        assert res == {"type": "abort", "reason": "reauth_successful"}
        mock_hass.config_entries.async_update_entry.assert_called_once()
        mock_hass.config_entries.async_reload.assert_awaited_once_with("re1")
