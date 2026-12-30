"""Enable Banking (PSD2 / Open Banking) async client for Home Assistant."""

from __future__ import annotations

import logging
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

import aiohttp
import jwt as _jwt
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import UpdateFailed

try:
    from homeassistant.helpers.update_coordinator import (  # type: ignore[attr-defined]
        UpdateFailedUnreachable,
    )
except ImportError:
    UpdateFailedUnreachable = UpdateFailed

from .analytics_rules import pick_last_transaction
from .const import DEFAULT_FETCH_TRANSACTIONS, DEFAULT_TRANSACTION_DAYS

_LOGGER = logging.getLogger(__name__)

ENABLE_BANKING_API_URL = "https://api.enablebanking.com"
JWT_TTL_SECONDS = 300  # 5m short-lived per-request JWT
_MAX_TX_PAGES = 20

# Prefer interim available (ITAV) over closing booked (CLBD)
_BALANCE_TYPE_PREFERENCE: tuple[str, ...] = ("ITAV", "CLBD", "XPCD", "ITBD", "OPBD")

_PSD2_PRODUCT_LABELS: dict[str, str] = {
    "CHECKING_ACCOUNT": "Checking Account",
    "CURRENT_ACCOUNT": "Checking Account",
    "CACC": "Checking Account",
    "SAVINGS_ACCOUNT": "Savings Account",
    "SVGS": "Savings Account",
    "CASH_ACCOUNT": "Cash Account",
    "CASH": "Cash Account",
    "CARD_ACCOUNT": "Card Account",
    "CARD": "Card Account",
    "LOAN_ACCOUNT": "Loan Account",
    "LOAN": "Loan Account",
}


def normalize_psd2_product_name(
    raw_product: str, aspsp_name: str = "", owner_name: str = ""
) -> str:
    """Normalize raw PSD2/ISO 20022 product enums or owner-name echoes into clean labels."""
    clean = str(raw_product or "").strip()
    owner_clean = str(owner_name or "").strip()
    aspsp_clean = str(aspsp_name or "").strip()

    if clean and owner_clean and clean.casefold() == owner_clean.casefold():
        clean = ""

    if not clean:
        return f"{aspsp_clean} Account" if aspsp_clean else "Account"

    upper = clean.upper()
    if upper in _PSD2_PRODUCT_LABELS:
        return _PSD2_PRODUCT_LABELS[upper]

    if "_" in clean and clean == upper:
        return clean.replace("_", " ").title()

    return clean


def mint_enable_banking_jwt(private_key_pem: str, app_id: str) -> str:
    """Sign and return a fresh Enable Banking RS256 JWT."""
    now = int(time.time())
    payload = {
        "iss": "enablebanking.com",
        "aud": "api.enablebanking.com",
        "iat": now,
        "exp": now + JWT_TTL_SECONDS,
    }
    return str(
        _jwt.encode(
            payload,
            private_key_pem.encode(),
            algorithm="RS256",
            headers={"typ": "JWT", "kid": app_id},
        )
    )


def select_preferred_balance(balances: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the best balance object by PSD2 balance_type preference."""
    by_type: dict[str, dict[str, Any]] = {}
    for bal in balances:
        btype = str(bal.get("balance_type") or "").upper()
        if btype and btype not in by_type:
            by_type[btype] = bal
    for pref in _BALANCE_TYPE_PREFERENCE:
        if pref in by_type:
            return by_type[pref]
    return balances[0] if balances else None


def _compute_days_remaining(valid_until: str | None) -> int | None:
    if not valid_until:
        return None
    try:
        dt = datetime.fromisoformat(valid_until.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return max(0, (dt - datetime.now(UTC)).days)
    except (TypeError, ValueError):
        return None


class EnableBankingClient:
    """Async client wrapping Enable Banking AIS endpoints."""

    def __init__(
        self,
        hass: HomeAssistant,
        app_id: str,
        private_key_pem: str,
        aspsp_name: str,
        country: str = "DE",
        session_id: str = "",
        valid_until: str | None = None,
        transaction_days: int = DEFAULT_TRANSACTION_DAYS,
        fetch_transactions: bool = DEFAULT_FETCH_TRANSACTIONS,
    ) -> None:
        self.hass = hass
        self.app_id = app_id.strip()
        self.private_key_pem = private_key_pem.strip()
        self.aspsp_name = aspsp_name
        self.country = country.upper()
        self.session_id = session_id
        self.valid_until = valid_until
        self.transaction_days = max(transaction_days, 1)
        self.fetch_transactions = fetch_transactions

    def _headers(self) -> dict[str, str]:
        token = mint_enable_banking_jwt(self.private_key_pem, self.app_id)
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        session = async_get_clientsession(self.hass)
        url = f"{ENABLE_BANKING_API_URL}{path}"
        try:
            async with session.request(
                method,
                url,
                headers=self._headers(),
                params=params,
                json=json_body,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                raw = await resp.json(content_type=None)
                if resp.status == 429:
                    retry_after = resp.headers.get("Retry-After", "later")
                    raise UpdateFailed(
                        f"Enable Banking PSD2 rate limit hit (retry after {retry_after})"
                    )
                if resp.status in (401, 403):
                    msg = (
                        raw.get("message")
                        if isinstance(raw, dict)
                        else f"HTTP {resp.status}"
                    )
                    raise ConfigEntryAuthFailed(
                        f"Enable Banking auth/consent error: {msg}"
                    )
                if resp.status >= 400:
                    msg = (
                        raw.get("message")
                        if isinstance(raw, dict)
                        else f"HTTP {resp.status}"
                    )
                    raise UpdateFailed(
                        f"Enable Banking API error ({resp.status}): {msg}"
                    )
                return raw
        except (ConfigEntryAuthFailed, UpdateFailed):
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailedUnreachable(f"Enable Banking connection failed: {err}") from err
        except Exception as err:
            raise UpdateFailed(f"Enable Banking connection failed: {err}") from err

    async def async_get_aspsps(
        self, country: str | None = "DE"
    ) -> list[dict[str, Any]]:
        """Return available banks (ASPSPs) for a country, or all countries when None/empty."""
        params = {"country": country.upper()} if country else None
        data = await self._request("GET", "/aspsps", params=params)
        aspsps = data.get("aspsps", []) if isinstance(data, dict) else []
        return [a for a in aspsps if isinstance(a, dict) and a.get("name")]

    async def async_start_auth(
        self,
        redirect_url: str,
        state: str,
        valid_days: int = 90,
        psu_type: str = "personal",
    ) -> str:
        """Initiate PSD2 consent and return bank authorization redirect URL."""
        valid_until = (datetime.now(UTC) + timedelta(days=valid_days)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        body = {
            "access": {"valid_until": valid_until},
            "aspsp": {"name": self.aspsp_name, "country": self.country},
            "state": state,
            "redirect_url": redirect_url,
            "psu_type": psu_type,
        }
        data = await self._request("POST", "/auth", json_body=body)
        url = data.get("url") if isinstance(data, dict) else None
        if not url:
            raise UpdateFailed("Enable Banking /auth did not return a redirect URL")
        return str(url)

    async def async_create_session(self, code: str) -> dict[str, Any]:
        """Exchange authorization code for a persistent session_id."""
        data = await self._request(
            "POST", "/sessions", json_body={"code": code.strip()}
        )
        if not isinstance(data, dict) or not data.get("session_id"):
            raise UpdateFailed("Enable Banking /sessions did not return session_id")
        self.session_id = str(data["session_id"])
        access = data.get("access") or {}
        if isinstance(access, dict) and access.get("valid_until"):
            self.valid_until = str(access["valid_until"])
        return data

    async def async_get_transactions(
        self,
        account_uid: str,
        date_from: date,
        date_to: date,
        tx_status: str | None = None,
    ) -> list[dict[str, Any]]:
        txs: list[dict[str, Any]] = []
        cont_key: str | None = None
        for _ in range(_MAX_TX_PAGES):
            params: dict[str, Any] = {
                "date_from": date_from.isoformat(),
                "date_to": date_to.isoformat(),
            }
            if tx_status:
                params["transaction_status"] = tx_status
            if cont_key:
                params["continuation_key"] = cont_key
            data = await self._request(
                "GET", f"/accounts/{account_uid}/transactions", params=params
            )
            if not isinstance(data, dict):
                break
            for raw in data.get("transactions") or []:
                amt_obj = raw.get("transaction_amount") or {}
                amt = float(amt_obj.get("amount") or 0.0)
                if (
                    str(raw.get("credit_debit_indicator") or "").upper() == "DBIT"
                    and amt > 0
                ):
                    amt = -amt
                remittance = raw.get("remittance_information") or raw.get(
                    "remittance_information_unstructured"
                )
                purpose = (
                    " ".join(str(x) for x in remittance if x)
                    if isinstance(remittance, list)
                    else str(remittance or "")
                ).strip()
                if not purpose:
                    btc = raw.get("bank_transaction_code") or {}
                    purpose = str(
                        raw.get("note")
                        or raw.get("additional_information")
                        or (btc.get("description") or btc.get("sub_code") or btc.get("code") if isinstance(btc, dict) else "")
                        or raw.get("reference_number")
                        or ""
                    ).strip()
                applicant = str(
                    (raw.get("creditor") or {}).get("name")
                    or (raw.get("debtor") or {}).get("name")
                    or (raw.get("ultimate_creditor") or {}).get("name")
                    or (raw.get("ultimate_debtor") or {}).get("name")
                    or (raw.get("creditor_account") or {}).get("iban")
                    or (raw.get("debtor_account") or {}).get("iban")
                    or ""
                ).strip()
                tx_date = str(raw.get("booking_date") or raw.get("value_date") or "")
                tx_item: dict[str, Any] = {
                    "amount": amt,
                    "currency": str(amt_obj.get("currency") or "EUR"),
                    "date": tx_date,
                    "purpose": purpose,
                    "applicant_name": applicant,
                }
                raw_tx_id = str(
                    raw.get("entry_reference")
                    or raw.get("transaction_id")
                    or raw.get("reference_number")
                    or ""
                ).strip()
                if not raw_tx_id:
                    from .history_store import compute_transaction_id

                    raw_tx_id = compute_transaction_id(account_uid, tx_item)
                tx_item["tx_id"] = raw_tx_id
                txs.append(tx_item)
            cont_key = data.get("continuation_key")
            if not cont_key:
                break
        txs.sort(key=lambda t: t.get("date", ""), reverse=True)
        return txs

    async def async_fetch_all_data(self) -> dict[str, Any]:
        """Fetch all Enable Banking accounts, balances, and optional transactions."""
        if not self.session_id:
            raise ConfigEntryAuthFailed("Enable Banking session_id is missing")
        sess = await self._request("GET", f"/sessions/{self.session_id}")
        if not isinstance(sess, dict):
            raise UpdateFailed("Invalid Enable Banking session response")
        access = sess.get("access") or {}
        if isinstance(access, dict) and access.get("valid_until"):
            self.valid_until = str(access["valid_until"])
        if str(sess.get("status") or "").upper() in ("REVOKED", "EXPIRED"):
            raise ConfigEntryAuthFailed("PSD2 consent expired or revoked")

        days_rem = _compute_days_remaining(self.valid_until)
        if days_rem is not None and days_rem <= 0:
            raise ConfigEntryAuthFailed("PSD2 consent expired")

        today = date.today()
        tx_start = today - timedelta(days=self.transaction_days)
        accounts_data: dict[str, dict[str, Any]] = {}
        total_balance = 0.0
        primary_currency = "EUR"

        # Some ASPSPs return accounts as bare UID strings + full dicts in accounts_data
        raw_accounts = sess.get("accounts_data") or sess.get("accounts") or []
        accounts_by_uid: dict[str, dict[str, Any]] = {}
        for item in sess.get("accounts_data") or []:
            if isinstance(item, dict) and item.get("uid"):
                accounts_by_uid[str(item["uid"])] = item

        for raw_acc in raw_accounts:
            if isinstance(raw_acc, str):
                uid = raw_acc.strip()
                acc: dict[str, Any] = accounts_by_uid.get(uid, {})
            elif isinstance(raw_acc, dict):
                acc = raw_acc
                raw_id = acc.get("account_id")
                uid = str(
                    acc.get("uid") or (raw_id if isinstance(raw_id, str) else "") or ""
                )
            else:
                continue
            if not uid:
                continue
            acc_id_obj = (
                acc.get("account_id") if isinstance(acc.get("account_id"), dict) else {}
            )
            iban = str(
                acc_id_obj.get("iban")
                or (acc_id_obj.get("other") or {}).get("identification")
                or acc.get("iban")
                or ""
            )
            product_name = str(acc.get("product") or acc.get("name") or "")
            if not product_name or not iban:
                try:
                    det = await self._request("GET", f"/accounts/{uid}/details")
                    if isinstance(det, dict):
                        product_name = product_name or str(
                            det.get("product") or det.get("name") or ""
                        )
                        if not iban:
                            det_id = det.get("account_id")
                            if isinstance(det_id, dict):
                                iban = str(
                                    det_id.get("iban")
                                    or (det_id.get("other") or {}).get("identification")
                                    or ""
                                )
                            iban = iban or str(det.get("iban") or "")
                except Exception as det_err:
                    _LOGGER.debug(
                        "Enable Banking details fetch skipped for account: %s", det_err
                    )
            owner_name = str(acc.get("owner_name") or "")
            product_name = normalize_psd2_product_name(
                product_name, self.aspsp_name, owner_name
            )
            currency = str(acc.get("currency") or "EUR")

            bal_resp = await self._request("GET", f"/accounts/{uid}/balances")
            balances = (
                bal_resp.get("balances", []) if isinstance(bal_resp, dict) else []
            )
            chosen = select_preferred_balance(balances)
            bal_amt = 0.0
            bal_date = str(today)
            bal_type = ""
            if chosen:
                amt_obj = chosen.get("balance_amount") or {}
                bal_amt = float(amt_obj.get("amount") or 0.0)
                currency = str(amt_obj.get("currency") or currency)
                bal_date = str(chosen.get("reference_date") or today)
                bal_type = str(chosen.get("balance_type") or "")

            tx_list: list[dict[str, Any]] = []
            if self.fetch_transactions:
                try:
                    tx_list = await self.async_get_transactions(uid, tx_start, today)
                except Exception as err:
                    _LOGGER.debug(
                        "Enable Banking transactions failed for %s: %s", uid, err
                    )

            account_key = iban or uid
            accounts_data[account_key] = {
                "iban": iban,
                "bic": "",
                "account_number": uid,
                "subaccount": "",
                "blz": "PSD2",
                "type": str(acc.get("cash_account_type") or "balance"),
                "product_name": product_name,
                "owner_name": owner_name,
                "balance": bal_amt,
                "balance_type": bal_type,
                "currency": currency,
                "balance_date": bal_date,
                "status": "ok",
                "credit_limit": 0.0,
                "available": bal_amt,
                "transactions": tx_list,
                "last_transaction": pick_last_transaction(tx_list),
                "scheduled_debits": [],
                "scheduled_debits_count": 0,
            }
            total_balance += bal_amt
            primary_currency = currency

        return {
            "connection_type": "enable_banking",
            "bank_code": "PSD2",
            "bank_name": self.aspsp_name,
            "accounts": accounts_data,
            "holdings_accounts": {},
            "total_balance": round(total_balance, 2),
            "total_holdings": 0.0,
            "net_worth": round(total_balance, 2),
            "currency": primary_currency,
            "auth": {
                "current_tan_mechanism": "PSD2 / Open Banking OAuth",
                "tan_mechanisms": ["Enable Banking OAuth2"],
            },
            "psd2_consent_valid_until": self.valid_until,
            "psd2_days_remaining": days_rem,
            "tan_required": False,
            "last_update_success": True,
        }
