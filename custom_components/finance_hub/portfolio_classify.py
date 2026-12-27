"""Asset, cash account classification, interest rate, and mover helpers."""

from __future__ import annotations

import html
import logging
import re
from typing import Any

ETC_KEYWORDS = (
    "euwax",
    "xetra-gold",
    "xetra gold",
    "boerse stuttg. euwax",
    "physical gold",
    "physical silver",
    "gold etc",
    "silver etc",
    "silber etc",
    "gold bullion",
    "commodity",
    "rohstoff",
    "edelmetall",
    "wisdomtree physical",
    "ishares physical",
    "invesco physical",
    "xtrackers ie physical",
    "amundi physical",
    "sprott physical",
)
_STANDALONE_ETC_RE = re.compile(r"\betc\b", re.IGNORECASE)

ETF_KEYWORDS = (
    "etf",
    "ucits",
    "msci",
    "ftse",
    "ishares",
    "isiv-",
    "ishs",
    "i.eb.",
    "vanguard",
    "xtrackers",
    "x(ie)-",
    "x(i)-",
    "amundi",
    "invesco",
    "spdr",
    "stoxx",
    "nasdaq 100",
    "s&p 500",
    "all-world",
    "wt-",
    "im2-",
    "glx-",
)

CRYPTO_KEYWORDS = (
    "bitcoin",
    "btc",
    "ethereum",
    "eth",
    "solana",
    "crypto",
    "coinshares",
    "21shares",
    "bitwise",
    "ripple",
    "xrp",
    "cardano",
)

CASH_ACCOUNT_TYPES = (
    "girokonto",
    "tagesgeld",
    "festgeld",
    "verrechnungskonto",
    "bargeld",
    "receivable",
)

_FESTGELD_KEYWORDS = (
    "festgeld",
    "term deposit",
    "fixed deposit",
    "laufzeit",
    "kaution",
    "mietkaution",
)
_BARGELD_KEYWORDS = ("bargeld", "barzahlung", "wallet", "geldbeutel")
_RECEIVABLE_KEYWORDS = (
    "darlehen",
    "forderung",
    "geliehen",
    "auslage",
    "loan",
    "receivable",
    "privatdarlehen",
    "privatkredit",
    "rückzahlung",
)
_TAGESGELD_KEYWORDS = (
    "tagesgeld",
    "extra-konto",
    "extra konto",
    "sparkonto",
    "zinskonto",
    "savings",
    "call money",
)
_VERRECHNUNGSKONTO_KEYWORDS = (
    "verrechnungskonto",
    "verr.kto",
    "cashkonto",
    "trade republic",
    "trading 212",
    "trading212",
    "clearing",
)
_GIROKONTO_KEYWORDS = ("girokonto", "giro", "checking")


def classify_asset(
    position: dict[str, Any],
    asset_overrides: dict[str, str] | None = None,
) -> str:
    """Classify a holding/position into etf, etc, stock, crypto, or other."""
    overrides = asset_overrides or {}
    isin = str(position.get("isin") or "").strip().upper()
    ticker = str(position.get("ticker") or "").strip().upper()
    if isin and isin in overrides:
        return overrides[isin]
    if ticker and ticker in overrides:
        return overrides[ticker]

    inst_type = str(position.get("instrument_type") or "").lower()
    if "crypto" in inst_type:
        return "crypto"
    if "etc" in inst_type or "commodity" in inst_type:
        return "etc"

    name_lower = html.unescape(str(position.get("name") or "")).lower()
    if any(kw in name_lower for kw in CRYPTO_KEYWORDS) or ticker in {
        "BTC",
        "ETH",
        "SOL",
        "XRP",
    }:
        return "crypto"
    if any(kw in name_lower for kw in ETC_KEYWORDS) or _STANDALONE_ETC_RE.search(
        name_lower
    ):
        return "etc"
    if ("etf" in inst_type and "stock" not in inst_type) or "fund" in inst_type:
        return "etf"
    if any(kw in name_lower for kw in ETF_KEYWORDS):
        return "etf"
    if "bond" in inst_type or "anleihe" in name_lower:
        return "other"
    return "stock"


def _normalize_fints_holdings(
    holdings_accounts: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Normalize FinTS depot holdings into the unified position format."""
    positions: list[dict[str, Any]] = []
    for depot in holdings_accounts.values():
        broker = str(
            depot.get("bank_name") or depot.get("product_name") or "FinTS Depot"
        )
        for h in depot.get("holdings", []):
            isin = str(h.get("isin") or "").strip()
            name = html.unescape(str(h.get("name") or isin or "Unknown")).strip()
            pieces = float(h.get("pieces") or 0.0)
            unit_price = float(h.get("market_value") or 0.0)
            market_val = float(h.get("total_value") or (pieces * unit_price))
            acq_price = float(h.get("acquisition_price") or 0.0)
            invested = (
                pieces * acq_price if (pieces > 0 and acq_price > 0) else market_val
            )
            pnl = float(h.get("profit_loss") or (market_val - invested))
            pnl_pct = float(
                h.get("profit_loss_percent")
                or ((pnl / invested * 100.0) if invested > 0 else 0.0)
            )
            positions.append(
                {
                    "id": isin or name,
                    "isin": isin,
                    "ticker": "",
                    "name": name,
                    "broker": broker,
                    "provider": "fints",
                    "quantity": round(pieces, 6),
                    "current_price": round(unit_price, 4),
                    "market_value": round(market_val, 2),
                    "invested": round(invested, 2),
                    "profit_loss": round(pnl, 2),
                    "profit_loss_percent": round(pnl_pct, 2),
                    "daily_pnl": 0.0,
                    "daily_pnl_percent": 0.0,
                    "instrument_type": "",
                    "currency": str(h.get("currency") or "EUR"),
                }
            )
    return positions


def classify_cash_account_type(
    name: str,
    bank_name: str = "",
    explicit_type: str = "",
) -> str:
    """Classify a liquid/cash account into girokonto, tagesgeld, festgeld, or verrechnungskonto."""
    norm_explicit = str(explicit_type or "").strip().lower()
    if norm_explicit in CASH_ACCOUNT_TYPES:
        return norm_explicit
    haystack = f"{name} {bank_name}".lower()
    if any(kw in haystack for kw in _FESTGELD_KEYWORDS):
        return "festgeld"
    if any(kw in haystack for kw in _BARGELD_KEYWORDS):
        return "bargeld"
    if any(kw in haystack for kw in _RECEIVABLE_KEYWORDS):
        return "receivable"
    if any(kw in haystack for kw in _TAGESGELD_KEYWORDS):
        return "tagesgeld"
    if "ing" in haystack and "verrechnung" in haystack:
        return "tagesgeld"
    if any(kw in haystack for kw in _VERRECHNUNGSKONTO_KEYWORDS):
        return "verrechnungskonto"
    if any(kw in haystack for kw in _GIROKONTO_KEYWORDS):
        return "girokonto"
    return "girokonto"


def resolve_account_interest_rate(
    name: str,
    bank_name: str = "",
    explicit_rate: float | str | None = None,
    ecb_deposit_rate: float = 0.0,
    *,
    iban: str = "",
    rate_overrides: dict[str, float] | None = None,
) -> tuple[float, str]:
    """Resolve annual interest rate (%) and source for an account."""
    overrides = rate_overrides or {}
    clean_iban = iban.replace(" ", "").upper()
    if clean_iban and clean_iban in overrides:
        return round(float(overrides[clean_iban]), 2), "configured"
    if name and name in overrides:
        return round(float(overrides[name]), 2), "configured"
    if isinstance(explicit_rate, str) and explicit_rate.strip().lower() == "ecb":
        return round(float(ecb_deposit_rate), 2), "ECB Deposit Rate"
    if explicit_rate is not None and str(explicit_rate).strip() != "":
        try:
            return round(float(explicit_rate), 2), "configured"
        except (TypeError, ValueError) as _exc:
            logging.getLogger(__name__).debug(
                "Ignored exception in portfolio_classify.py: %s", _exc
            )
    haystack = f"{name} {bank_name}".lower()
    if "trade republic" in haystack:
        return round(float(ecb_deposit_rate), 2), "ECB Deposit Rate (Trade Republic)"
    if "extra-konto" in haystack or "extra konto" in haystack:
        return 1.0, "ING Extra-Konto default"
    return 0.0, "none"


def _top_and_flop(
    positions: list[dict[str, Any]],
) -> tuple[
    dict[str, Any] | None,
    dict[str, Any] | None,
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    """Compute top/flop single mover and top-5/flop-5 lists by return %."""
    if not positions:
        return None, None, [], []
    ranked_desc = sorted(
        positions,
        key=lambda p: (
            float(p.get("profit_loss_percent") or 0.0),
            float(p.get("profit_loss") or 0.0),
        ),
        reverse=True,
    )
    ranked_asc = list(reversed(ranked_desc))
    return ranked_desc[0], ranked_asc[0], ranked_desc[:5], ranked_asc[:5]


def _is_traderepublic_account(name: str, bank_name: str = "") -> bool:
    """Return True if an account belongs to Trade Republic."""
    haystack = f"{name} {bank_name}".lower()
    return "trade republic" in haystack or "traderepublic" in haystack
