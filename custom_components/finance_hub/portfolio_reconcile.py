"""Canonical account deduplication and broker-vs-holdings reconciliation helpers."""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from .dedup import canonical_institution_name

_LOGGER = logging.getLogger(__name__)


def build_canonical_accounts_list(portfolio: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a deduplicated canonical list: each cash account once + each real depot once."""
    out: list[dict[str, Any]] = []
    seen_cash: set[str] = set()
    for ca in portfolio.get("cash_accounts") or []:
        if not isinstance(ca, dict):
            continue
        cat = str(ca.get("account_category") or "girokonto").lower()
        ident = str(
            ca.get("id")
            or ca.get("account_id")
            or ca.get("iban")
            or f"{ca.get('broker') or ''}:{ca.get('name') or ''}"
        ).strip()
        key = ident.replace(" ", "").upper()
        if key and key in seen_cash:
            continue
        if key:
            seen_cash.add(key)
        item = dict(ca)
        item.setdefault(
            "kind", "clearing" if cat in ("verrechnungskonto", "tagesgeld") else "cash"
        )
        out.append(item)

    seen_depots: set[str] = set()
    for dep in portfolio.get("depots_list") or []:
        if not isinstance(dep, dict):
            continue
        if dep.get("kind") and dep.get("kind") != "depot":
            continue
        ident = str(
            dep.get("id")
            or dep.get("iban")
            or dep.get("account_number")
            or f"{dep.get('broker') or ''}:{dep.get('name') or ''}"
        ).strip()
        key = ident.replace(" ", "").upper()
        if key and key in seen_depots:
            continue
        if key:
            seen_depots.add(key)
        item = dict(dep)
        item.setdefault("kind", "depot")
        out.append(item)

    # Fallback for callers passing only konten_list without cash_accounts
    if not portfolio.get("cash_accounts"):
        for k_acc in portfolio.get("konten_list") or []:
            if not isinstance(k_acc, dict):
                continue
            ident = str(k_acc.get("id") or k_acc.get("iban") or k_acc.get("name") or "")
            key = ident.replace(" ", "").upper()
            if key and key in seen_cash:
                continue
            if key:
                seen_cash.add(key)
            out.append(dict(k_acc))
    return out


def compute_broker_reconciliation(
    depots_list: list[dict[str, Any]],
    positions: list[dict[str, Any]],
    fints_holdings_accounts: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compare per-depot and per-broker reported balances against holdings sums."""
    warnings: list[dict[str, Any]] = []
    for d_key, dep in fints_holdings_accounts.items():
        if not isinstance(dep, dict):
            continue
        reported = float(dep.get("total_value") or 0.0)
        holdings = [h for h in (dep.get("holdings") or []) if isinstance(h, dict)]
        h_sum = sum(
            float(
                h.get("total_value")
                or (float(h.get("pieces") or 0) * float(h.get("market_value") or 0))
            )
            for h in holdings
        )
        if reported > 0 and not holdings:
            warnings.append(
                {
                    "scope": "depot",
                    "broker": canonical_institution_name(
                        str(dep.get("bank_name") or "FinTS")
                    ),
                    "depot": str(dep.get("product_name") or d_key),
                    "reported_balance": round(reported, 2),
                    "holdings_sum": 0.0,
                    "diff_eur": round(-reported, 2),
                    "reason": "missing_holdings",
                }
            )
            _LOGGER.warning(
                "Reconciliation warning (%s): balance %.2f with 0 holdings",
                d_key,
                reported,
            )
        elif abs(h_sum - reported) > max(1.0, 0.005 * max(abs(h_sum), abs(reported))):
            diff = round(h_sum - reported, 2)
            warnings.append(
                {
                    "scope": "depot",
                    "broker": canonical_institution_name(
                        str(dep.get("bank_name") or "FinTS")
                    ),
                    "depot": str(dep.get("product_name") or d_key),
                    "reported_balance": round(reported, 2),
                    "holdings_sum": round(h_sum, 2),
                    "diff_eur": diff,
                    "reason": "depot_holdings_mismatch",
                }
            )
            _LOGGER.warning(
                "Reconciliation warning (%s): holdings %.2f vs reported %.2f (diff %.2f)",
                d_key,
                h_sum,
                reported,
                diff,
            )

    depot_by_broker: dict[str, float] = defaultdict(float)
    for dep in depots_list:
        if dep.get("kind") == "depot":
            b = canonical_institution_name(str(dep.get("broker") or ""))
            if b:
                depot_by_broker[b] += float(dep.get("balance") or 0.0)
    pos_by_broker: dict[str, float] = defaultdict(float)
    for pos in positions:
        b = canonical_institution_name(str(pos.get("broker") or ""))
        if b:
            pos_by_broker[b] += float(pos.get("market_value") or 0.0)
    for b in sorted(set(depot_by_broker) | set(pos_by_broker)):
        dep_tot = round(depot_by_broker.get(b, 0.0), 2)
        pos_tot = round(pos_by_broker.get(b, 0.0), 2)
        if abs(pos_tot - dep_tot) > max(1.0, 0.005 * max(abs(pos_tot), abs(dep_tot))):
            diff = round(pos_tot - dep_tot, 2)
            warnings.append(
                {
                    "scope": "broker",
                    "broker": b,
                    "reported_balance": dep_tot,
                    "holdings_sum": pos_tot,
                    "diff_eur": diff,
                    "reason": "broker_holdings_mismatch",
                }
            )
            _LOGGER.warning(
                "Broker reconciliation warning (%s): holdings %.2f vs depots %.2f (diff %.2f)",
                b,
                pos_tot,
                dep_tot,
                diff,
            )
    return warnings
