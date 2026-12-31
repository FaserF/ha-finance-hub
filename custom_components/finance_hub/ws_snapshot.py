"""Snapshot payload builder for the Finance & Banking Copilot WebSocket API."""

from __future__ import annotations

import base64
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from .analytics import enrich_transactions
from .const import (
    CONF_CONNECTION_TYPE,
    CONF_INCLUDE_PAPER_TRADING,
    CONF_TR_AUTH_MODE,
    CONF_TR_PHONE_NUMBER,
    CONF_TR_REFRESH_TOKEN,
    CONF_TR_SESSION_TOKEN,
    CONNECTION_TYPE_HUB,
    CONNECTION_TYPE_TR_NATIVE,
    DEFAULT_INCLUDE_PAPER_TRADING,
    DEFAULT_TR_AUTH_MODE,
    DOMAIN,
)
from .discovery import is_paper_trading_entry
from .helpers import mask_iban, mask_phone, sanitize_connection_title
from .merchant_logos import build_logo_url
from .providers import (
    CONNECTION_TYPE_ALPACA,
    CONNECTION_TYPE_FINANZFLUSS,
    CONNECTION_TYPE_MONEYMANAGER,
    CONNECTION_TYPE_TRADING212,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _jwt_ttl(tok: str | None) -> int | None:
    if not tok or tok.count(".") < 2:
        return None
    try:
        p = tok.split(".")[1]
        p += "=" * (-len(p) % 4)
        exp = json.loads(base64.urlsafe_b64decode(p)).get("exp")
        return max(0, int(exp) - int(time.time())) if exp else None
    except Exception:  # noqa: BLE001
        return None


def _downsample_snapshots(
    snaps: list[dict[str, Any]], max_points: int = 400
) -> list[dict[str, Any]]:
    """Keep first, last, and evenly spaced snapshots so MAX charts remain fast."""
    if len(snaps) <= max_points:
        return snaps
    step = (len(snaps) - 1) / (max_points - 1)
    idxs = sorted({round(i * step) for i in range(max_points - 1)} | {len(snaps) - 1})
    return [snaps[i] for i in idxs]


def build_copilot_snapshot(hass: HomeAssistant, hub: Any) -> dict[str, Any]:
    """Assemble the full finance_hub/copilot_snapshot payload."""
    domain_data = hass.data.get(DOMAIN, {})
    data = hub.data or {}
    hub_opts = hub._get_hub_options() if hasattr(hub, "_get_hub_options") else {}
    include_paper = bool(
        hub_opts.get(CONF_INCLUDE_PAPER_TRADING, DEFAULT_INCLUDE_PAPER_TRADING)
    )
    accounts: list[dict[str, Any]] = []
    connections: list[dict[str, Any]] = []
    tr_status: dict[str, Any] | None = None

    provider_kind_map = {
        "fints": "FinTS",
        "enable_banking": "Open Banking",
        "native_traderepublic": "Direkt-API",
        "native_trading212": "Direkt-API",
        "native_alpaca": "Broker-API",
        "native_finanzfluss": "Portfolio-Sync",
        "native_moneymanager": "Haushaltsbuch",
    }

    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.disabled_by is not None:
            continue
        ctype = str(entry.data.get(CONF_CONNECTION_TYPE) or "fints")
        if ctype == CONNECTION_TYPE_HUB:
            continue
        entry_is_paper = is_paper_trading_entry(entry)
        coord = domain_data.get(entry.entry_id)
        online = bool(getattr(coord, "last_update_success", False)) if coord else False
        display_title = sanitize_connection_title(entry.title or ctype, ctype)
        needs_reauth = False
        if ctype == CONNECTION_TYPE_TR_NATIVE:
            keeper = domain_data.get(f"{entry.entry_id}_tr_keeper")
            needs_reauth = not bool(getattr(keeper, "last_ok", False)) and not online
        connections.append(
            {
                "entry_id": entry.entry_id,
                "title": display_title,
                "display_title": display_title,
                "provider_kind": provider_kind_map.get(ctype, "Bank"),
                "type": ctype,
                "online": online,
                "needs_reauth": needs_reauth,
                "is_paper": entry_is_paper,
            }
        )
        if entry_is_paper and not include_paper:
            continue
        if ctype == CONNECTION_TYPE_TR_NATIVE:
            cdata = (getattr(coord, "data", None) or {}) if coord else {}
            keeper = domain_data.get(f"{entry.entry_id}_tr_keeper")
            masked_phone = mask_phone(entry.data.get(CONF_TR_PHONE_NUMBER, ""))
            tr_status = {
                "entry_id": entry.entry_id,
                "phone_number": masked_phone,
                "has_session": bool(entry.data.get(CONF_TR_SESSION_TOKEN)),
                "has_refresh": bool(entry.data.get(CONF_TR_REFRESH_TOKEN)),
                "session_ttl": _jwt_ttl(entry.data.get(CONF_TR_SESSION_TOKEN)),
                "refresh_ttl": _jwt_ttl(entry.data.get(CONF_TR_REFRESH_TOKEN)),
                "keep_alive_ok": bool(getattr(keeper, "last_ok", False)),
                "auth_mode": str(
                    entry.options.get(
                        CONF_TR_AUTH_MODE,
                        entry.data.get(CONF_TR_AUTH_MODE, DEFAULT_TR_AUTH_MODE),
                    )
                ),
                "addon_detected": bool(getattr(coord, "addon_detected", False)),
                "addon_url": str(getattr(coord, "addon_url", "") or ""),
                "addon_logged_in": bool(getattr(coord, "addon_logged_in", False)),
                "exemption_total": float(cdata.get("exemption_total") or 0),
                "exemption_used": float(cdata.get("exemption_used") or 0),
                "savings_plans_count": int(cdata.get("savings_plans_count") or 0),
            }
            accounts.append(
                {
                    "name": f"Trade Republic Cash ({masked_phone})"
                    if masked_phone
                    else "Trade Republic Cash",
                    "bank": "Trade Republic",
                    "type": ctype,
                    "balance": float(cdata.get("available_cash") or 0),
                    "currency": "EUR",
                    "online": online,
                }
            )
            continue

        if coord is None or not getattr(coord, "data", None):
            continue
        cdata = coord.data
        if ctype == CONNECTION_TYPE_TRADING212:
            accounts.append(
                {
                    "name": entry.title or "Trading 212 Cash",
                    "bank": "Trading 212",
                    "type": ctype,
                    "balance": float(cdata.get("free_cash") or 0),
                    "currency": str(cdata.get("currency") or "EUR"),
                    "online": online,
                }
            )
            continue
        if ctype == CONNECTION_TYPE_ALPACA:
            accounts.append(
                {
                    "name": entry.title or "Alpaca Cash",
                    "bank": "Alpaca Markets",
                    "type": ctype,
                    "balance": float(cdata.get("cash") or 0),
                    "currency": str(cdata.get("currency") or "USD"),
                    "online": online,
                }
            )
            continue
        if ctype == CONNECTION_TYPE_FINANZFLUSS:
            for acc in cdata.get("accounts") or []:
                if not isinstance(acc, dict):
                    continue
                accounts.append(
                    {
                        "name": str(acc.get("name") or "Finanzfluss Account"),
                        "bank": str(
                            acc.get("institution")
                            or acc.get("bank_name")
                            or "Finanzfluss"
                        ),
                        "type": ctype,
                        "balance": float(acc.get("balance") or 0),
                        "currency": str(acc.get("currency") or "EUR"),
                        "online": online,
                    }
                )
            continue
        if ctype == CONNECTION_TYPE_MONEYMANAGER:
            for item in (cdata.get("dashboard_data") or {}).get("assetRatio") or []:
                if not isinstance(item, dict) or not item.get("assetName"):
                    continue
                accounts.append(
                    {
                        "name": str(item["assetName"]),
                        "bank": "MoneyManager",
                        "type": ctype,
                        "balance": float(
                            str(item.get("assetMoney") or 0).replace(",", "") or 0
                        ),
                        "currency": "EUR",
                        "online": bool(getattr(coord, "server_available", False)),
                    }
                )
            continue
        bank = str(cdata.get("bank_name") or entry.title or "FinTS")
        for acc in (coord.data.get("accounts") or {}).values():
            acc_label = str(
                acc.get("product_name")
                or acc.get("name")
                or mask_iban(acc.get("iban"))
                or "Account"
            )
            accounts.append(
                {
                    "name": acc_label,
                    "bank": bank,
                    "type": ctype,
                    "balance": float(acc.get("balance") or 0),
                    "currency": str(acc.get("currency") or "EUR"),
                    "online": online,
                }
            )

    snapshots = _downsample_snapshots(hub.history_store.get_recent_snapshots(3650), 400)
    raw_unsorted = list(
        data.get("transactions") or hub.history_store.get_all_transactions()
    )
    all_raw_txs = sorted(
        raw_unsorted,
        key=lambda t: (str(t.get("date") or "")[:10], str(t.get("id") or "")),
        reverse=True,
    )
    own_ibans = set(data.get("own_ibans") or [])
    own_names = set(data.get("own_names") or [])
    custom_rules = list(hub.history_store.data.get("category_rules") or [])
    paired_ids = {str(x) for x in (data.get("paired_transfer_ids") or [])}
    exclusions = list(hub.history_store.data.get("exclusions") or [])
    excluded_tx_ids = {
        str(e.get("item_id"))
        for e in exclusions
        if e.get("item_type") == "tx" and e.get("status") == "excluded"
    }
    excluded_accounts = {
        str(e.get("item_id")).lower()
        for e in exclusions
        if e.get("item_type") == "account" and e.get("status") == "excluded"
    } | {str(a).lower() for a in (hub.history_store.data.get("hidden_accounts") or []) if str(a)}
    reimbursements = dict(hub.history_store.data.get("reimbursements") or {})

    # Keep newest 1500 transactions plus all manual bookings for Haushaltsbuch history
    tx_slice = all_raw_txs[:1500]
    slice_ids = {str(t.get("id") or "") for t in tx_slice}
    for t in all_raw_txs[1500:]:
        if str(t.get("source") or "") == "manual" and str(t.get("id") or "") not in slice_ids:
            tx_slice.append(t)
    txs = enrich_transactions(
        tx_slice,
        own_ibans=own_ibans,
        own_names=own_names,
        custom_rules=custom_rules,
    )
    for tx in txs:
        if str(tx.get("id") or "") in paired_ids:
            tx["is_internal"] = True
            tx["category"] = "Internal"
        if logo := build_logo_url(
            str(
                tx.get("display_name")
                or tx.get("applicant_name")
                or tx.get("purpose")
                or ""
            )
        ):
            tx["logo_url"] = logo
    now_utc = datetime.now(UTC)
    cache_key = (
        len(all_raw_txs),
        str(all_raw_txs[0].get("id") or "") if all_raw_txs else "",
        round(sum(float(t.get("amount") or 0.0) for t in all_raw_txs[:200]), 2),
        tuple((str(r.get("pattern") or ""), str(r.get("category") or "")) for r in custom_rules),
        len(paired_ids),
        tuple(sorted(excluded_tx_ids)),
        tuple(sorted(excluded_accounts)),
        len(reimbursements),
        now_utc.strftime("%Y-%m-%d"),
    )
    cached_cf = getattr(hub, "_snapshot_cf_cache", None)
    analytics_payload = dict(data.get("analytics") or {})
    if (
        isinstance(cached_cf, tuple)
        and len(cached_cf) == 2
        and cached_cf[0] == cache_key
    ):
        cashflow_by_range = cached_cf[1]
    else:
        range_cutoffs = {
            "1D": (now_utc - timedelta(days=1)).strftime("%Y-%m-%d"),
            "7D": (now_utc - timedelta(days=7)).strftime("%Y-%m-%d"),
            "30D": (now_utc - timedelta(days=30)).strftime("%Y-%m-%d"),
            "90D": (now_utc - timedelta(days=90)).strftime("%Y-%m-%d"),
            "YTD": f"{now_utc.year}-01-01",
            "1Y": (now_utc - timedelta(days=365)).strftime("%Y-%m-%d"),
            "MAX": "",
        }
        enriched_all = enrich_transactions(
            all_raw_txs,
            own_ibans=own_ibans,
            own_names=own_names,
            custom_rules=custom_rules,
        )
        cashflow_by_range = {}
        for r_key, cutoff in range_cutoffs.items():
            inc = 0.0
            exp = 0.0
            for t in enriched_all:
                tid = str(t.get("id") or "")
                aid = str(t.get("account_id") or "")
                if (
                    t.get("is_internal")
                    or tid in paired_ids
                    or tid in excluded_tx_ids
                    or aid.lower() in excluded_accounts
                    or str(t.get("source") or "").lower() == "paperless_pending"
                ):
                    continue
                if cutoff and str(t.get("date") or "") < cutoff:
                    continue
                amt = float(t.get("amount") or 0.0)
                if tid in reimbursements and amt > 0:
                    exp = max(0.0, exp - amt)
                elif amt > 0:
                    inc += amt
                elif amt < 0:
                    exp += abs(amt)
            if inc == 0.0 and exp == 0.0 and r_key in ("1Y", "MAX", "YTD"):
                m_cutoff = cutoff[:7] if cutoff else ""
                for m in analytics_payload.get("monthly_series") or []:
                    ym = str(m.get("month") or "")
                    if not m_cutoff or ym >= m_cutoff:
                        inc += float(m.get("income") or 0.0)
                        exp += float(m.get("expenses") or 0.0)
            sav_pct = ((inc - exp) / inc * 100.0) if inc > 0 else 0.0
            cashflow_by_range[r_key] = {
                "income": round(inc, 2),
                "expenses": round(exp, 2),
                "net": round(inc - exp, 2),
                "savings_rate": round(sav_pct, 1),
            }
        try:
            hub._snapshot_cf_cache = (cache_key, cashflow_by_range)
        except AttributeError as _exc:
            logging.getLogger(__name__).debug(
                "Ignored exception in ws_snapshot.py: %s", _exc
            )
    analytics_payload["cashflow_by_range"] = cashflow_by_range
    manual_accounts = [
        {**acc, "iban": mask_iban(acc.get("iban")) if acc.get("iban") else ""}
        for acc in (hub.history_store.data.get("manual_accounts") or {}).values()
        if isinstance(acc, dict)
    ]
    sanitized_degraded = [
        {**d, "name": sanitize_connection_title(str(d.get("name") or ""))}
        for d in (data.get("degraded_providers") or [])
        if isinstance(d, dict)
    ]
    return {
        "portfolio": data.get("portfolio", {}),
        "portfolio_history": data.get("portfolio_history", []),
        "analytics": analytics_payload,
        "xray": data.get("xray", {}),
        "plus": data.get("plus", {}),
        "personal_briefing": list(
            (data.get("plus") or {}).get("personal_briefing") or []
        ),
        "safe_to_spend_config": dict(
            hub.history_store.data.get("safe_to_spend_config") or {}
        ),
        "inflation_source": data.get("inflation_source", ""),
        "macro": data.get("macro", {}),
        "snapshots": snapshots,
        "accounts": accounts,
        "manual_accounts": manual_accounts,
        "category_rules": list(hub.history_store.data.get("category_rules") or []),
        "budgets": dict(hub.history_store.data.get("budgets") or {}),
        "connections": connections,
        "traderepublic": tr_status,
        "transactions": txs,
        "degraded_providers": sanitized_degraded,
        "reviewed_tx_ids": list(hub.history_store.data.get("reviewed_tx_ids") or []),
        "contracts_lifecycle": list(data.get("contracts_lifecycle") or []),
        "contract_merge_candidates": list(data.get("contract_merge_candidates") or []),
        "insurances_summary": dict(data.get("insurances_summary") or {}),
        "unclear_queue": dict(data.get("unclear_queue") or {}),
        "life_areas": dict(data.get("life_areas") or {}),
        "tax_summary": dict(data.get("tax_summary") or {}),
        "hidden_accounts": list(hub.history_store.data.get("hidden_accounts") or []),
        "reimbursements": dict(hub.history_store.data.get("reimbursements") or {}),
    }
