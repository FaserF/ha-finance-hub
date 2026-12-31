"""Unified multi-broker portfolio, asset-class, and Top/Flop analytics."""

from __future__ import annotations

import html
from collections import defaultdict
from typing import Any

from .dedup import (
    canonical_institution_name,
    deduplicate_cash_accounts,
    deduplicate_positions,
)
from .helpers import sanitize_account_name
from .portfolio_classify import (
    CASH_ACCOUNT_TYPES,
    CRYPTO_KEYWORDS,
    ETC_KEYWORDS,
    ETF_KEYWORDS,
    _is_traderepublic_account,
    _normalize_fints_holdings,
    _top_and_flop,
    classify_asset,
    classify_cash_account_type,
    resolve_account_interest_rate,
)
from .portfolio_reconcile import (
    build_canonical_accounts_list,
    compute_broker_reconciliation,
)

__all__ = [
    "CASH_ACCOUNT_TYPES",
    "CRYPTO_KEYWORDS",
    "ETC_KEYWORDS",
    "ETF_KEYWORDS",
    "_is_traderepublic_account",
    "_normalize_fints_holdings",
    "_top_and_flop",
    "build_canonical_accounts_list",
    "classify_asset",
    "classify_cash_account_type",
    "compute_broker_reconciliation",
    "compute_portfolio_analytics",
    "resolve_account_interest_rate",
]


def compute_portfolio_analytics(
    *,
    fints_accounts: dict[str, dict[str, Any]],
    fints_holdings_accounts: dict[str, dict[str, Any]],
    external_data: dict[str, Any],
    manual_accounts: dict[str, dict[str, Any]],
    asset_overrides: dict[str, str] | None = None,
    inflation_rate: float = 2.2,
    ecb_deposit_rate: float = 0.0,
    interest_rate_overrides: dict[str, float] | None = None,
    security_name_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Aggregate cash, depots, asset classes, interest, and Top/Flop movers across all sources."""
    tr_broker = (external_data.get("brokers") or {}).get("trade_republic") or {}
    tr_stale = bool(tr_broker.get("stale", False))
    tr_primary_available = bool(
        tr_broker.get(
            "available",
            tr_broker.get("cash", 0.0) > 0
            or tr_broker.get("depot_value", 0.0) > 0
            or tr_broker.get("positions_count", 0) > 0,
        )
    )
    tr_primary_fresh = tr_primary_available and not tr_stale
    tr_fallback_available = False
    deduplicated_accounts: list[str] = []
    fints_cash = 0.0

    cash_accounts: list[dict[str, Any]] = []
    for _key, a in fints_accounts.items():
        raw_acc_type = str(a.get("account_type") or "").strip().lower()
        raw_name = str(
            a.get("display_name") or a.get("product_name") or a.get("name") or ""
        ).strip()
        bank_name = canonical_institution_name(str(a.get("bank_name") or "FinTS"))
        bal = round(float(a.get("balance") or 0.0), 2)
        # Skip depot entries (e.g. Finanzfluss 01_depot) so they never leak as 0 EUR checking accounts
        if raw_acc_type in ("01_depot", "depot", "securities") or (
            bal == 0.0 and raw_name.lower().endswith("depot")
        ):
            continue
        acc_iban = str(a.get("iban") or "")
        cat = classify_cash_account_type(raw_name, bank_name, raw_acc_type)
        acc_name = sanitize_account_name(
            raw_name, bank_name=bank_name, category=cat, iban=acc_iban
        )
        if _is_traderepublic_account(acc_name, bank_name):
            tr_fallback_available = True
            if tr_primary_fresh and not a.get("stale"):
                deduplicated_accounts.append(f"{bank_name}: {acc_name} ({bal:.2f} EUR)")
                continue
        fints_cash += bal
        rate, rate_src = resolve_account_interest_rate(
            acc_name,
            bank_name,
            a.get("interest_rate"),
            ecb_deposit_rate,
            iban=acc_iban,
            rate_overrides=interest_rate_overrides,
        )
        provider = (
            "psd2_fallback"
            if _is_traderepublic_account(acc_name, bank_name)
            else str(a.get("connection_type") or "fints")
        )
        cash_accounts.append(
            {
                "id": str(a.get("id") or acc_iban or f"{bank_name}:{acc_name}").lower(),
                "account_id": str(a.get("account_id") or a.get("id") or acc_iban or f"{bank_name}:{acc_name}"),
                "name": acc_name,
                "iban": acc_iban,
                "broker": bank_name,
                "account_category": cat,
                "balance": bal,
                "interest_rate": rate,
                "interest_source": rate_src,
                "annual_interest": round(bal * (rate / 100.0), 2),
                "currency": str(a.get("currency") or "EUR"),
                "provider": provider,
                "stale": bool(a.get("stale", False)),
            }
        )

    for ext_acc in external_data.get("accounts", []):
        if ext_acc.get("type") == "cash":
            raw_ext_name = str(ext_acc.get("name") or "External Cash")
            broker = canonical_institution_name(
                str(ext_acc.get("broker") or "External")
            )
            bal = round(float(ext_acc.get("balance") or 0.0), 2)
            ext_iban = str(ext_acc.get("iban") or "")
            cat = classify_cash_account_type(
                raw_ext_name, broker, str(ext_acc.get("account_category") or "")
            )
            acc_name = sanitize_account_name(
                raw_ext_name, bank_name=broker, category=cat, iban=ext_iban
            )
            rate, rate_src = resolve_account_interest_rate(
                acc_name,
                broker,
                ext_acc.get("interest_rate"),
                ecb_deposit_rate,
                iban=ext_iban,
                rate_overrides=interest_rate_overrides,
            )
            cash_accounts.append(
                {
                    "id": str(ext_acc.get("id") or ext_iban or f"{broker}:{acc_name}").lower(),
                    "account_id": str(ext_acc.get("account_id") or ext_acc.get("id") or ext_iban or f"{broker}:{acc_name}"),
                    "name": acc_name,
                    "iban": ext_iban,
                    "broker": broker,
                    "account_category": cat,
                    "balance": bal,
                    "interest_rate": rate,
                    "interest_source": rate_src,
                    "annual_interest": round(bal * (rate / 100.0), 2),
                    "currency": str(ext_acc.get("currency") or "EUR"),
                    "provider": str(
                        ext_acc.get("provider") or broker.lower().replace(" ", "_")
                    ),
                    "stale": bool(ext_acc.get("stale", False)),
                }
            )

    ext_cash = float(external_data.get("total_cash") or 0.0)
    manual_cash = 0.0
    manual_depot = 0.0
    manual_other = 0.0
    for acc in manual_accounts.values():
        bal = float(acc.get("balance") or 0.0)
        acc_type = str(acc.get("type") or "cash").lower()
        if acc_type == "depot":
            manual_depot += bal
        elif acc_type == "cash" or acc_type in CASH_ACCOUNT_TYPES:
            manual_cash += bal
            acc_name = str(acc.get("name") or acc.get("id") or "Manual")
            cat = classify_cash_account_type(acc_name, "Manual", acc_type)
            rate, rate_src = resolve_account_interest_rate(
                acc_name,
                "Manual",
                acc.get("interest_rate"),
                ecb_deposit_rate,
                iban=str(acc.get("iban") or ""),
                rate_overrides=interest_rate_overrides,
            )
            cash_accounts.append(
                {
                    "id": str(acc.get("id") or f"manual:{acc_name}").lower(),
                    "account_id": str(acc.get("id") or f"manual:{acc_name}"),
                    "name": acc_name,
                    "broker": "Manual",
                    "account_category": cat,
                    "balance": round(bal, 2),
                    "interest_rate": rate,
                    "interest_source": rate_src,
                    "annual_interest": round(bal * (rate / 100.0), 2),
                    "currency": str(acc.get("currency") or "EUR"),
                }
            )
        else:
            manual_other += bal

    cash_accounts, dedup_extra = deduplicate_cash_accounts(cash_accounts)
    deduplicated_accounts.extend(dedup_extra)

    positions = deduplicate_positions(
        _normalize_fints_holdings(fints_holdings_accounts)
        + list(external_data.get("positions", []))
    )

    by_class: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_broker: dict[str, float] = defaultdict(float)
    total_invested = 0.0
    total_pnl = 0.0

    name_map = {
        k.upper(): html.unescape(v).strip() for k, v in (security_name_map or {}).items() if v
    }
    for pos in positions:
        pos["broker"] = canonical_institution_name(str(pos.get("broker") or "Broker"))
        if pos.get("name"):
            pos["name"] = html.unescape(str(pos["name"])).strip()
        asset_cls = classify_asset(pos, asset_overrides)
        pos["asset_class"] = asset_cls
        isin = str(pos.get("isin") or "").strip().upper()
        if isin and isin in name_map:
            clean_nm = name_map[isin]
            if pos.get("name") and pos.get("name") != clean_nm:
                pos.setdefault("raw_name", pos["name"])
            pos["display_name"] = clean_nm
            pos["name"] = clean_nm
        else:
            pos.setdefault("display_name", pos.get("name"))
        if not pos.get("logo_url"):
            if len(isin) == 12 and isin[:2].isalpha():
                pos["logo_url"] = f"https://assets.parqet.com/logos/isin/{isin}"
        by_class[asset_cls].append(pos)
        by_broker[pos["broker"]] += float(pos.get("market_value") or 0.0)
        total_invested += float(pos.get("invested") or 0.0)
        total_pnl += float(pos.get("profit_loss") or 0.0)

    etfs_total = sum(float(p["market_value"]) for p in by_class["etf"])
    stocks_total = sum(float(p["market_value"]) for p in by_class["stock"])
    crypto_total = sum(float(p["market_value"]) for p in by_class["crypto"])
    etc_total = sum(float(p["market_value"]) for p in by_class["etc"])
    other_total = sum(float(p["market_value"]) for p in by_class["other"])

    if cash_accounts:
        total_cash = sum(float(ca.get("balance") or 0.0) for ca in cash_accounts)
    else:
        total_cash = fints_cash + ext_cash + manual_cash

    positions_total = etfs_total + stocks_total + crypto_total + etc_total + other_total
    fints_unitemized = sum(
        float(d.get("total_value") or 0.0)
        for d in fints_holdings_accounts.values()
        if not d.get("holdings")
    )
    raw_ext_depot = float(external_data.get("total_depot") or 0.0)
    ext_unitemized = raw_ext_depot if not external_data.get("positions") else 0.0
    total_depot = positions_total + fints_unitemized + ext_unitemized + manual_depot
    net_worth = total_cash + total_depot + manual_other
    inflation_adj = net_worth / (1.0 + max(inflation_rate, 0.0) / 100.0)

    by_cash_category: dict[str, float] = defaultdict(float)
    expected_annual_interest = 0.0
    for ca in cash_accounts:
        by_cash_category[str(ca.get("account_category") or "girokonto")] += float(
            ca.get("balance") or 0.0
        )
        expected_annual_interest += float(ca.get("annual_interest") or 0.0)
        broker_name = canonical_institution_name(str(ca.get("broker") or "").strip())
        if broker_name:
            by_broker[broker_name] += float(ca.get("balance") or 0.0)

    expected_monthly_interest = expected_annual_interest / 12.0
    weighted_cash_rate = (
        (expected_annual_interest / total_cash * 100.0) if total_cash > 0 else 0.0
    )
    real_cash_yield = weighted_cash_rate - inflation_rate

    top_stock, flop_stock, top_5_stocks, flop_5_stocks = _top_and_flop(
        by_class["stock"]
    )
    top_etf, flop_etf, top_5_etfs, flop_5_etfs = _top_and_flop(by_class["etf"])
    top_crypto, flop_crypto, top_5_crypto, flop_5_crypto = _top_and_flop(
        by_class["crypto"]
    )
    top_etc, flop_etc, top_5_etc, flop_5_etc = _top_and_flop(by_class["etc"])

    ex_limit = float(external_data.get("exemption_limit") or 0.0)
    ex_used = float(external_data.get("exemption_used") or 0.0)

    # Group individual depots + clearing accounts vs non-depot cash/manual accounts
    depots_list: list[dict[str, Any]] = []
    konten_list: list[dict[str, Any]] = []
    fints_name_counts: dict[tuple[str, str], int] = defaultdict(int)
    for d_key, dep in fints_holdings_accounts.items():
        if not isinstance(dep, dict):
            continue
        b_name = canonical_institution_name(str(dep.get("bank_name") or "FinTS Depot"))
        p_name = str(dep.get("product_name") or dep.get("account_number") or d_key)
        fints_name_counts[(b_name, p_name)] += 1

    for d_key, dep in fints_holdings_accounts.items():
        if not isinstance(dep, dict):
            continue
        holdings = [h for h in (dep.get("holdings") or []) if isinstance(h, dict)]
        dep_val = sum(
            float(
                h.get("total_value")
                or (float(h.get("pieces") or 0) * float(h.get("market_value") or 0))
            )
            for h in holdings
        ) or float(dep.get("total_value") or 0.0)
        b_name = canonical_institution_name(str(dep.get("bank_name") or "FinTS Depot"))
        base_name = str(dep.get("product_name") or dep.get("account_number") or d_key)
        dep_iban = str(dep.get("iban") or "").replace(" ", "").upper()
        dep_acc_no = str(dep.get("account_number") or "").strip()
        ident = dep_iban or dep_acc_no or d_key
        label = (
            f"{base_name} (•••{ident[-4:]})"
            if fints_name_counts[(b_name, base_name)] > 1 and len(ident) >= 4
            else base_name
        )
        depots_list.append(
            {
                "id": ident,
                "iban": dep_iban,
                "account_number": dep_acc_no,
                "name": label,
                **({"raw_name": base_name} if label != base_name else {}),
                "broker": b_name,
                "provider": "fints",
                "currency": str(dep.get("currency") or "EUR"),
                "holdings_count": len(holdings),
                "balance": round(dep_val, 2),
                "kind": "depot",
            }
        )
    for b_key, b_label in (
        ("trade_republic", "Trade Republic"),
        ("trading_212", "Trading 212"),
        ("alpaca", "Alpaca Markets"),
    ):
        b_info = (external_data.get("brokers") or {}).get(b_key) or {}
        if float(b_info.get("depot_value") or 0.0) > 0:
            depots_list.append(
                {
                    "id": f"depot_{b_key}",
                    "name": f"{b_label} Depot",
                    "broker": b_label,
                    "provider": b_key,
                    "currency": "EUR",
                    "holdings_count": int(b_info.get("positions_count") or 0),
                    "balance": round(float(b_info["depot_value"]), 2),
                    "kind": "depot",
                }
            )
    for ca in cash_accounts:
        cat = str(ca.get("account_category") or "girokonto")
        item = {
            **({"id": str(ca["id"])} if ca.get("id") else {}),
            **({"iban": str(ca["iban"])} if ca.get("iban") else {}),
            "name": str(ca.get("name") or "Account"),
            "broker": str(ca.get("broker") or ""),
            "balance": round(float(ca.get("balance") or 0.0), 2),
            "category": cat,
            "kind": "clearing" if cat in ("verrechnungskonto", "tagesgeld") else "cash",
        }
        if cat == "verrechnungskonto" or "extra-konto" in str(item["name"]).lower():
            depots_list.append(item)
        else:
            konten_list.append(item)
    depots_list.sort(key=lambda x: float(x["balance"]), reverse=True)
    konten_list.sort(key=lambda x: float(x["balance"]), reverse=True)
    reconciliation_warnings = compute_broker_reconciliation(
        depots_list, positions, fints_holdings_accounts
    )

    return {
        "total_net_worth": round(net_worth, 2),
        "inflation_adjusted_net_worth": round(inflation_adj, 2),
        "inflation_rate": round(inflation_rate, 2),
        "total_cash": round(total_cash, 2),
        "girokonto_total": round(by_cash_category["girokonto"], 2),
        "tagesgeld_total": round(by_cash_category["tagesgeld"], 2),
        "festgeld_total": round(by_cash_category["festgeld"], 2),
        "verrechnungskonto_total": round(by_cash_category["verrechnungskonto"], 2),
        "bargeld_total": round(by_cash_category["bargeld"], 2),
        "receivable_total": round(by_cash_category["receivable"], 2),
        "ecb_deposit_rate": round(ecb_deposit_rate, 2),
        "expected_annual_interest": round(expected_annual_interest, 2),
        "expected_monthly_interest": round(expected_monthly_interest, 2),
        "weighted_cash_interest_rate": round(weighted_cash_rate, 2),
        "real_cash_yield_percent": round(real_cash_yield, 2),
        "cash_accounts": cash_accounts,
        "depots_list": depots_list,
        "konten_list": konten_list,
        "depots_group_total": round(sum(float(x["balance"]) for x in depots_list), 2),
        "konten_group_total": round(sum(float(x["balance"]) for x in konten_list), 2),
        "total_depot": round(total_depot, 2),
        "total_invested": round(total_invested, 2),
        "unrealized_pnl": round(total_pnl, 2),
        "unrealized_pnl_percent": round(
            (total_pnl / total_invested * 100.0) if total_invested > 0 else 0.0, 2
        ),
        "etfs_total": round(etfs_total, 2),
        "stocks_total": round(stocks_total, 2),
        "crypto_total": round(crypto_total, 2),
        "etc_total": round(etc_total, 2),
        "other_total": round(other_total, 2),
        "reconciliation_warnings": reconciliation_warnings,
        "positions_count": len(positions),
        "all_positions": positions,
        "by_broker": {k: round(v, 2) for k, v in by_broker.items()},
        "external_brokers": external_data.get("brokers", {}),
        "deduplicated_accounts": deduplicated_accounts,
        "provider_status": {
            "trade_republic": {
                "active": (
                    "ha-traderepublic"
                    if tr_primary_available
                    else ("psd2_fallback" if tr_fallback_available else "none")
                ),
                "primary_available": tr_primary_available,
                "fallback_available": tr_fallback_available,
            }
        },
        "top_stock": top_stock,
        "flop_stock": flop_stock,
        "top_5_stocks": top_5_stocks,
        "flop_5_stocks": flop_5_stocks,
        "top_etf": top_etf,
        "flop_etf": flop_etf,
        "top_5_etfs": top_5_etfs,
        "flop_5_etfs": flop_5_etfs,
        "top_crypto": top_crypto,
        "flop_crypto": flop_crypto,
        "top_5_crypto": top_5_crypto,
        "flop_5_crypto": flop_5_crypto,
        "top_etc": top_etc,
        "flop_etc": flop_etc,
        "top_5_etc": top_5_etc,
        "flop_5_etc": flop_5_etc,
        "exemption_order_limit": round(ex_limit, 2),
        "exemption_order_used": round(ex_used, 2),
        "exemption_order_remaining": round(max(0.0, ex_limit - ex_used), 2),
    }
