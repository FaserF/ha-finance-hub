"""AI-assisted matching, forecasting, Year-in-Review (YoY), categorization, and anomaly detection."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import Any

from .ai_engine import async_call_ha_ai_json

_LOGGER = logging.getLogger(__name__)


def _is_excluded_from_stats(tx: dict[str, Any]) -> bool:
    """Exclude pending invoices, internal transfers, zero holds, and security trades."""
    if str(tx.get("source") or "") == "paperless_pending":
        return True
    if bool(tx.get("is_internal")):
        return True
    if float(tx.get("amount") or 0.0) == 0.0:
        return True
    hay = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
    return "wp.abrechnung" in hay or "wertpapierabrechnung" in hay


def compute_yearly_metrics(
    transactions: list[dict[str, Any]],
    snapshots: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Aggregate exact per-year cashflow, top categories, and depot deltas."""
    buckets: dict[str, dict[str, Any]] = {}
    for tx in transactions:
        if _is_excluded_from_stats(tx):
            continue
        raw_date = str(tx.get("date") or "")[:4]
        if not raw_date.isdigit():
            continue
        b = buckets.setdefault(
            raw_date,
            {"income": 0.0, "expenses": 0.0, "tx_count": 0, "cats": defaultdict(float)},
        )
        amt = float(tx.get("amount") or 0.0)
        if amt >= 0:
            b["income"] += amt
        else:
            b["expenses"] += abs(amt)
            cat = str(tx.get("category") or "Other")
            b["cats"][cat] += abs(amt)
        b["tx_count"] += 1

    snaps_by_year: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for dkey, snap in (snapshots or {}).items():
        if len(dkey) >= 4 and dkey[:4].isdigit() and isinstance(snap, dict):
            snaps_by_year[dkey[:4]].append((dkey, snap))

    out: dict[str, dict[str, Any]] = {}
    for yr in sorted(buckets.keys()):
        b = buckets[yr]
        inc = round(b["income"], 2)
        exp = round(b["expenses"], 2)
        net = round(inc - exp, 2)
        rate = round((net / inc) * 100.0, 1) if inc > 0 else 0.0
        top_cats = sorted(
            ((k, round(v, 2)) for k, v in b["cats"].items()),
            key=lambda x: x[1],
            reverse=True,
        )[:6]
        entry: dict[str, Any] = {
            "year": int(yr),
            "income": inc,
            "expenses": exp,
            "net_savings": net,
            "savings_rate_pct": rate,
            "tx_count": b["tx_count"],
            "top_categories": [{"category": k, "amount": v} for k, v in top_cats],
        }
        ys = sorted(snaps_by_year.get(yr, []), key=lambda x: x[0])
        if ys:
            start_nw = float(ys[0][1].get("net_worth") or 0.0)
            end_nw = float(ys[-1][1].get("net_worth") or 0.0)
            start_dep = float(ys[0][1].get("total_depot") or 0.0)
            end_dep = float(ys[-1][1].get("total_depot") or 0.0)
            entry["net_worth_end"] = round(end_nw, 2)
            entry["net_worth_delta"] = round(end_nw - start_nw, 2)
            entry["depot_end"] = round(end_dep, 2)
            entry["depot_delta"] = round(end_dep - start_dep, 2)
        out[yr] = entry
    return out


def compute_forecast_baseline(
    transactions: list[dict[str, Any]],
    snapshots: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute trailing 12-month monthly average baseline and simple 12m projection."""
    cutoff = (date.today() - timedelta(days=365)).isoformat()
    monthly_inc: dict[str, float] = defaultdict(float)
    monthly_exp: dict[str, float] = defaultdict(float)
    for tx in transactions:
        if _is_excluded_from_stats(tx):
            continue
        d = str(tx.get("date") or "")[:10]
        if len(d) < 7 or d < cutoff:
            continue
        ym = d[:7]
        amt = float(tx.get("amount") or 0.0)
        if amt >= 0:
            monthly_inc[ym] += amt
        else:
            monthly_exp[ym] += abs(amt)

    months = sorted(set(monthly_inc) | set(monthly_exp))
    n = max(len(months), 1)
    avg_inc = round(sum(monthly_inc.values()) / n, 2)
    avg_exp = round(sum(monthly_exp.values()) / n, 2)
    avg_net = round(avg_inc - avg_exp, 2)

    latest_depot = 0.0
    if snapshots:
        latest_key = max(snapshots.keys())
        latest_depot = float(snapshots[latest_key].get("total_depot") or 0.0)

    return {
        "months_sampled": len(months),
        "avg_monthly_income": avg_inc,
        "avg_monthly_expenses": avg_exp,
        "avg_monthly_savings": avg_net,
        "projected_12m_savings": round(avg_net * 12, 2),
        "depot_current": round(latest_depot, 2),
        "depot_projection_conservative": round(
            latest_depot * 1.04 + max(avg_net * 12, 0), 2
        ),
        "depot_projection_expected": round(
            latest_depot * 1.07 + max(avg_net * 12, 0), 2
        ),
    }


def detect_anomaly_candidates(
    transactions: list[dict[str, Any]],
    *,
    max_items: int = 12,
) -> list[dict[str, Any]]:
    """Flag statistical spending outliers (>2.5x merchant median) in last 120 days."""
    cutoff = (date.today() - timedelta(days=120)).isoformat()
    by_merchant: dict[str, list[float]] = defaultdict(list)
    for tx in transactions:
        if _is_excluded_from_stats(tx):
            continue
        amt = float(tx.get("amount") or 0.0)
        if amt >= 0:
            continue
        m = str(tx.get("applicant_name") or "").strip().lower()
        if m:
            by_merchant[m].append(abs(amt))

    anomalies: list[dict[str, Any]] = []
    for tx in transactions:
        if _is_excluded_from_stats(tx):
            continue
        d = str(tx.get("date") or "")[:10]
        amt = float(tx.get("amount") or 0.0)
        if amt >= 0 or d < cutoff:
            continue
        m = str(tx.get("applicant_name") or "").strip().lower()
        hist = by_merchant.get(m, [])
        if len(hist) < 3:
            continue
        med = median(hist)
        val = abs(amt)
        if med >= 10.0 and val > med * 2.5:
            anomalies.append(
                {
                    "id": tx.get("id"),
                    "date": d,
                    "merchant": tx.get("applicant_name"),
                    "amount": round(-val, 2),
                    "median": round(med, 2),
                    "ratio": round(val / med, 2),
                }
            )
    anomalies.sort(key=lambda x: float(x["ratio"]), reverse=True)
    return anomalies[:max_items]


async def async_ai_match_document(
    hass: Any,
    ai_entity_id: str,
    invoice: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Ask HA AI entity to pick the best matching transaction index from close candidates."""
    if not ai_entity_id or not candidates:
        return None
    compact_cands = [
        {
            "idx": i,
            "date": c.get("date"),
            "amount": c.get("amount"),
            "account": c.get("account_id"),
            "applicant": str(c.get("applicant_name") or "")[:50],
            "purpose": str(c.get("purpose") or "")[:80],
        }
        for i, c in enumerate(candidates[:8])
    ]
    prompt = (
        "Ordne diese Rechnung genau einer Bankbuchung zu, falls es eindeutig derselbe Kauf/Vertrag ist. "
        'Antworte NUR als JSON: {"match_idx": <int oder null>, "confidence": 0.0..1.0}.\n'
        f"Rechnung: merchant={invoice.get('merchant')}, title={invoice.get('title')}, "
        f"date={invoice.get('date')}, amount={invoice.get('amount')}, ref={invoice.get('invoice_ref')}\n"
        f"Kandidaten: {compact_cands}"
    )
    res = await async_call_ha_ai_json(
        hass, ai_entity_id, prompt, task_name="finance_hub_doc_match"
    )
    idx = res.get("match_idx")
    conf = float(res.get("confidence") or 0.0)
    if isinstance(idx, int) and 0 <= idx < len(candidates) and conf >= 0.7:
        return candidates[idx]
    return None


async def async_generate_ai_insights(
    hass: Any,
    hub: Any,
    ai_entity_id: str,
    *,
    kind: str = "all",
    year: int | None = None,
    notify_service: str = "",
) -> dict[str, Any]:
    """Generate Forecast, Year-in-Review (YoY), Anomaly summary & categorization via HA AI."""
    from .const import (
        CONF_AI_ENABLED,
        CONF_AI_FORECAST,
        CONF_AI_YOY_REVIEW,
    )

    hub_opts = hub._get_hub_options() if hasattr(hub, "_get_hub_options") else {}
    ai_on = bool(ai_entity_id) and bool(hub_opts.get(CONF_AI_ENABLED, True))
    forecast_on = bool(hub_opts.get(CONF_AI_FORECAST, True))
    yoy_on = bool(hub_opts.get(CONF_AI_YOY_REVIEW, True))
    txs = hub.history_store.get_all_transactions()
    snaps = hub.history_store.data.get("snapshots") or {}
    now_iso = datetime.now(UTC).isoformat()
    insights = hub.history_store.data.setdefault("ai_insights", {})

    yearly = compute_yearly_metrics(txs, snaps)
    target_year = str(
        year or max((int(y) for y in yearly if y.isdigit()), default=date.today().year)
    )
    baseline = compute_forecast_baseline(txs, snaps)
    anomalies = detect_anomaly_candidates(txs)

    if kind in ("all", "forecast") and forecast_on:
        prompt = (
            "Erstelle eine knappe deutsche 12-Monats-Finanzprognose (3-4 Sätze) auf Basis dieser Zahlen. "
            'Antworte NUR als JSON: {"summary": "...", "confidence": "high|medium|low"}.\n'
            f"Daten: {baseline}"
        )
        llm = (
            await async_call_ha_ai_json(
                hass, ai_entity_id, prompt, task_name="finance_hub_forecast"
            )
            if ai_on
            else {}
        )
        insights["forecast"] = {
            **baseline,
            "summary": str(
                llm.get("summary")
                or f"Prognostizierte Ersparnis (12M): {baseline['projected_12m_savings']:.2f} EUR."
            ),
            "confidence": str(
                llm.get("confidence")
                or ("high" if baseline["months_sampled"] >= 10 else "medium")
            ),
            "updated_at": now_iso,
        }

    if kind in ("all", "yoy") and yoy_on:
        recent_years = {y: yearly[y] for y in sorted(yearly.keys())[-5:]}
        prompt = (
            f"Erstelle einen prägnanten deutschen Jahresrückblick für {target_year} mit Vergleich zu den Vorjahren (3-5 Sätze). "
            'Antworte NUR als JSON: {"summary": "..."}.\n'
            f"Jahresdaten: {recent_years}"
        )
        llm = (
            await async_call_ha_ai_json(
                hass, ai_entity_id, prompt, task_name="finance_hub_yoy"
            )
            if ai_on
            else {}
        )
        ty = yearly.get(target_year, {})
        insights["yoy"] = {
            "target_year": int(target_year),
            "savings_rate_pct": ty.get("savings_rate_pct", 0.0),
            "years": recent_years,
            "summary": str(
                llm.get("summary")
                or f"Jahresrückblick {target_year}: Sparquote {ty.get('savings_rate_pct', 0.0)}%."
            ),
            "updated_at": now_iso,
        }

    if kind in ("all", "anomalies"):
        prompt = (
            "Fasse diese auffälligen Abbuchungen kurz auf Deutsch zusammen (2-3 Sätze). "
            'Antworte NUR als JSON: {"summary": "..."}.\n'
            f"Anomalien: {anomalies[:6]}"
        )
        llm = (
            await async_call_ha_ai_json(
                hass, ai_entity_id, prompt, task_name="finance_hub_anomalies"
            )
            if anomalies
            else {}
        )
        insights["anomalies"] = {
            "count": len(anomalies),
            "anomalies": anomalies,
            "summary": str(
                llm.get("summary")
                or (
                    "Keine auffälligen Ausreißer in den letzten 120 Tagen."
                    if not anomalies
                    else f"{len(anomalies)} Ausreißer erkannt."
                )
            ),
            "updated_at": now_iso,
        }

    if hasattr(hub.history_store, "async_save"):
        await hub.history_store.async_save()

    if notify_service and "." in notify_service:
        dom, srv = notify_service.split(".", 1)
        msg = (
            insights.get("yoy", {}).get("summary")
            or insights.get("forecast", {}).get("summary")
            or ""
        )
        if msg:
            try:
                await hass.services.async_call(
                    dom,
                    srv,
                    {"title": "Finance Hub AI Update", "message": msg[:1000]},
                    blocking=False,
                )
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("AI notify call %s failed: %s", notify_service, exc)

    return insights
