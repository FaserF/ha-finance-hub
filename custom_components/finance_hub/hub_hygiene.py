"""Hub-level orchestration for contracts lifecycle, transfer pairing, unclear queue, and extensions."""

from __future__ import annotations

from datetime import date
from typing import Any

from .analytics import (
    categorize_transaction,
    compute_auto_budgets,
    compute_cashflow_analytics,
    enrich_transactions,
)
from .contracts_lifecycle import enrich_contracts_lifecycle
from .life_areas_tax import compute_life_areas, compute_tax_summary
from .merchant_logos import build_logo_url
from .smart_recurring import normalize_merchant_key
from .transfer_pairing import build_unclear_queue, compute_transfer_pairing


def compute_hub_analytics_and_hygiene(
    *,
    all_txs: list[dict[str, Any]],
    portfolio: dict[str, Any],
    store_data: dict[str, Any],
    own_ibans: set[str],
    own_names: set[str],
    amortize_annual_in_stats: bool,
    excluded_tx_ids: set[str],
    excluded_accounts: set[str],
    today: date | None = None,
) -> dict[str, Any]:
    """Compute auto-budgets, cashflow analytics, transfer pairing, contracts lifecycle, and unclear queue."""
    ref = today or date.today()
    hidden_accounts = {str(a).lower() for a in (store_data.get("hidden_accounts") or []) if str(a)}
    eff_excluded_accounts = {str(a).lower() for a in excluded_accounts} | hidden_accounts
    reimbursements = dict(store_data.get("reimbursements") or {})
    contracts_meta = dict(store_data.get("contracts_meta") or {})
    custom_rules = list(store_data.get("category_rules") or [])
    known_merchants = {
        str(k).strip().lower()
        for k, v in contracts_meta.items()
        if isinstance(v, dict) and v.get("status") != "rejected"
    }

    accounts_list = list(portfolio.get("cash_accounts") or []) + list(
        portfolio.get("accounts") or []
    )
    pairing = compute_transfer_pairing(
        all_txs,
        accounts_list,
        stored_pairs=list(store_data.get("transfer_pairs") or []),
        rejected_pairs=list(store_data.get("rejected_transfer_pairs") or []),
        known_merchant_keys=known_merchants,
    )
    paired_ids: set[str] = set(pairing["paired_ids"])

    auto_budgets = compute_auto_budgets(
        all_txs,
        store_data.get("budgets", {}),
        own_ibans=own_ibans,
        own_names=own_names,
        custom_rules=custom_rules,
        excluded_tx_ids=excluded_tx_ids,
        excluded_accounts=eff_excluded_accounts,
    )
    if auto_budgets and auto_budgets != store_data.get("budgets", {}):
        store_data["budgets"] = auto_budgets

    analytics = compute_cashflow_analytics(
        all_txs,
        own_ibans=own_ibans,
        own_names=own_names,
        custom_rules=custom_rules,
        budgets=store_data.get("budgets", {}),
        amortize_annual_in_stats=amortize_annual_in_stats,
        excluded_tx_ids=excluded_tx_ids,
        excluded_accounts=eff_excluded_accounts,
        recurring_rules=list(store_data.get("recurring_rules") or []),
        reimbursements=reimbursements,
        paired_transfer_ids=paired_ids,
    )

    contracts, merge_candidates, insurances_summary = enrich_contracts_lifecycle(
        list(analytics.get("subscriptions") or []),
        all_txs,
        contracts_meta,
        reimbursements,
        today=ref,
    )
    for c in (*contracts, *(insurances_summary.get("items") or [])):
        if logo := build_logo_url(str(c.get("name") or c.get("merchant") or "")):
            c["logo_url"] = logo
    # Replace subscriptions with enriched lifecycle items (excluding rejected)
    analytics["subscriptions"] = contracts
    analytics["subscriptions_count"] = len(contracts)
    analytics["subscriptions_monthly_cost"] = round(
        sum(
            float(c.get("effective_monthly_cost") or 0.0)
            for c in contracts
            if c.get("is_active", True)
        ),
        2,
    )

    # Also treat confirmed contract keys as known merchants for transfer pairing score
    def _cat_fn(tx: dict[str, Any]) -> str:
        return categorize_transaction(tx, custom_rules)

    active_txs = [
        tx
        for tx in all_txs
        if str(tx.get("id") or "") not in excluded_tx_ids
        and str(tx.get("account_id") or "") not in eff_excluded_accounts
    ]
    unclear_queue = build_unclear_queue(
        active_txs,
        list(pairing["uncertain_pairs"]),
        list(store_data.get("hidden_merchants") or []),
        _cat_fn,
        paired_ids=paired_ids,
    )

    # Attach normalized merchant keys to contracts for quick lookup
    known_with_active = known_merchants | {
        normalize_merchant_key({"applicant_name": c.get("name")})
        for c in contracts
        if c.get("status") == "confirmed"
    }
    _ = known_with_active

    life_areas = compute_life_areas(active_txs, contracts, list(store_data.get("life_areas") or []), months=6, today=ref)
    tax_summary = compute_tax_summary(active_txs, contracts, dict(store_data.get("tax_overrides") or {}), today=ref)
    enriched_txs = enrich_transactions(
        active_txs,
        own_ibans=own_ibans,
        own_names=own_names,
        custom_rules=custom_rules,
    )
    for tx in enriched_txs:
        if str(tx.get("id") or "") in paired_ids:
            tx["is_internal"] = True
            tx["category"] = "Internal"

    return {
        "analytics": analytics,
        "contracts_lifecycle": contracts,
        "contract_merge_candidates": merge_candidates,
        "insurances_summary": insurances_summary,
        "unclear_queue": unclear_queue,
        "life_areas": life_areas,
        "tax_summary": tax_summary,
        "auto_transfer_pairs": pairing["auto_pairs"],
        "paired_transfer_ids": sorted(paired_ids),
        "enriched_txs": enriched_txs,
        "hidden_accounts": sorted(hidden_accounts),
        "reimbursements": reimbursements,
    }


def dispatch_cancellation_events(
    hass: Any,
    contracts: list[dict[str, Any]],
    sent_alerts: set[tuple[str, str]],
) -> list[dict[str, Any]]:
    """Fire deduplicated HA bus events for contracts within 30d/7d/1d of cancellation deadline."""
    bus = getattr(hass, "bus", None)
    fired: list[dict[str, Any]] = []
    for c in contracts:
        level = c.get("cancellation_reminder_level")
        mkey = str(c.get("merchant_key") or "")
        if not mkey or level not in ("30d", "7d", "1d", "overdue"):
            continue
        token = (mkey, str(level))
        if token in sent_alerts:
            continue
        sent_alerts.add(token)
        event_data = {
            "merchant_key": mkey,
            "name": str(c.get("name") or mkey),
            "reminder_level": str(level),
            "last_cancellation_date": c.get("last_cancellation_date"),
            "days_until_cancellation": c.get("days_until_cancellation"),
        }
        if bus is not None and hasattr(bus, "async_fire"):
            bus.async_fire("finance_hub_contract_cancellation_due", event_data)
        fired.append(event_data)
    return fired
