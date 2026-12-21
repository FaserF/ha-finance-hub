"""Auto-discovery adapter for external broker and finance integrations."""

from __future__ import annotations

import logging
import os
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .discovery_brokers import (
    _collect_traderepublic,
    _collect_trading212,
    _extract_coordinator,
    _get_field,
    _normalize_position,
    _to_float,
    is_paper_trading_entry,
)

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "_collect_alpaca",
    "_collect_finanzfluss",
    "_collect_traderepublic",
    "_collect_trading212",
    "_extract_coordinator",
    "_get_field",
    "_normalize_position",
    "_to_float",
    "async_discover_nginx_wealth_ui",
    "discover_external_brokers",
    "is_paper_trading_entry",
]


def _collect_alpaca(
    hass: HomeAssistant, *, include_paper_trading: bool = False
) -> dict[str, Any]:
    """Collect normalized data from active Alpaca Markets entries."""
    from .const import CONF_CONNECTION_TYPE, DOMAIN
    from .providers import CONNECTION_TYPE_ALPACA

    result: dict[str, Any] = {
        "discovered": False,
        "skipped_paper": False,
        "cash": 0.0,
        "depot_value": 0.0,
        "positions": [],
        "accounts": [],
    }
    native = [
        (DOMAIN, e)
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.disabled_by is None
        and e.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_ALPACA
    ]
    legacy = [
        ("alpaca_markets", e)
        for e in hass.config_entries.async_entries("alpaca_markets")
        if e.disabled_by is None
    ]
    for ent_domain, entry in native + legacy:
        if not include_paper_trading and is_paper_trading_entry(entry):
            result["skipped_paper"] = True
            continue
        coord = _extract_coordinator(hass, ent_domain, entry)
        data = getattr(coord, "data", None) if coord is not None else None
        if not isinstance(data, dict):
            continue
        result["discovered"] = True
        cash = _to_float(data.get("cash"))
        equity = _to_float(data.get("portfolio_value") or data.get("equity"))
        depot = max(0.0, equity - cash)
        raw_pos = data.get("positions") or []
        positions = [
            {
                **_normalize_position(p, "Alpaca Markets"),
                "provider": "native_alpaca" if ent_domain == DOMAIN else "alpaca",
            }
            for p in raw_pos
            if isinstance(p, dict)
        ]
        if depot == 0.0 and positions:
            depot = sum(float(p["market_value"]) for p in positions)
        result["cash"] += cash
        result["depot_value"] += depot
        result["positions"].extend(positions)
        result["accounts"].append(
            {
                "id": f"alpaca_cash_{entry.entry_id}",
                "name": f"{entry.title or 'Alpaca'} Cash",
                "broker": "Alpaca Markets",
                "type": "cash",
                "provider": "native_alpaca" if ent_domain == DOMAIN else "alpaca",
                "online": getattr(coord, "last_update_success", True),
                "stale": bool(data.get("stale", False))
                if isinstance(data, dict)
                else False,
                "balance": round(cash, 2),
                "currency": str(data.get("currency") or "USD"),
            }
        )
    return result


def _collect_finanzfluss(
    hass: HomeAssistant, *, include_paper_trading: bool = False
) -> dict[str, Any]:
    """Collect normalized data from active Finanzfluss entries (Tier 4 fallback/enrichment)."""
    from .const import CONF_CONNECTION_TYPE, DOMAIN
    from .providers import CONNECTION_TYPE_FINANZFLUSS

    result: dict[str, Any] = {
        "discovered": False,
        "skipped_paper": False,
        "cash": 0.0,
        "depot_value": 0.0,
        "positions": [],
        "accounts": [],
        "exemption_limit": 0.0,
        "exemption_used": 0.0,
    }
    native = [
        (DOMAIN, e)
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.disabled_by is None
        and e.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_FINANZFLUSS
    ]
    legacy = [
        ("finanzfluss", e)
        for e in hass.config_entries.async_entries("finanzfluss")
        if e.disabled_by is None
    ]
    for ent_domain, entry in native + legacy:
        if not include_paper_trading and is_paper_trading_entry(entry):
            result["skipped_paper"] = True
            continue
        coord = _extract_coordinator(hass, ent_domain, entry)
        data = getattr(coord, "data", None) if coord is not None else None
        if not isinstance(data, dict):
            continue
        result["discovered"] = True
        for acc in data.get("accounts") or []:
            if not isinstance(acc, dict):
                continue
            bal = _to_float(acc.get("balance"))
            if acc.get("is_depot"):
                result["depot_value"] += bal
                continue
            result["cash"] += bal
            result["accounts"].append(
                {
                    "id": f"ff_{entry.entry_id}_{acc.get('name', 'acc')}",
                    "name": str(acc.get("name") or "Account"),
                    "broker": str(acc.get("bank_name") or "Finanzfluss"),
                    "iban": str(acc.get("iban") or ""),
                    "account_category": str(acc.get("account_type") or "girokonto"),
                    "type": "cash",
                    "provider": "native_finanzfluss"
                    if ent_domain == DOMAIN
                    else "finanzfluss",
                    "online": getattr(coord, "last_update_success", True),
                    "stale": bool(data.get("stale", False))
                    if isinstance(data, dict)
                    else False,
                    "balance": round(bal, 2),
                    "currency": str(acc.get("currency") or "EUR"),
                }
            )
        for pos in data.get("positions") or []:
            if isinstance(pos, dict):
                result["positions"].append(
                    {
                        **_normalize_position(
                            pos,
                            str(
                                pos.get("broker")
                                or pos.get("bankName")
                                or "Finanzfluss"
                            ),
                        ),
                        "provider": "native_finanzfluss"
                        if ent_domain == DOMAIN
                        else "finanzfluss",
                    }
                )
        result["exemption_limit"] += _to_float(data.get("exemption_total"))
        result["exemption_used"] += _to_float(data.get("exemption_used"))
    return result


def discover_external_brokers(
    hass: HomeAssistant,
    *,
    include_traderepublic: bool = True,
    include_trading212: bool = True,
    include_paper_trading: bool = False,
) -> dict[str, Any]:
    """Discover and aggregate external broker integrations configured in HA."""
    brokers: dict[str, Any] = {}
    all_positions: list[dict[str, Any]] = []
    all_accounts: list[dict[str, Any]] = []
    excluded_brokers: set[str] = set()
    total_cash = 0.0
    total_depot = 0.0
    exemption_limit = 0.0
    exemption_used = 0.0

    if include_traderepublic:
        tr = _collect_traderepublic(hass, include_paper_trading=include_paper_trading)
        if tr["discovered"]:
            tr_available = bool(
                tr["cash"] > 0 or tr["depot_value"] > 0 or len(tr["positions"]) > 0
            )
            brokers["trade_republic"] = {
                "cash": round(tr["cash"], 2),
                "depot_value": round(tr["depot_value"], 2),
                "positions_count": len(tr["positions"]),
                "available": tr_available,
                "stale": bool(tr.get("stale", False)),
            }
            total_cash += tr["cash"]
            total_depot += tr["depot_value"]
            exemption_limit += tr["exemption_limit"]
            exemption_used += tr["exemption_used"]
            all_positions.extend(tr["positions"])
            all_accounts.extend(tr["accounts"])
        elif tr.get("skipped_paper"):
            excluded_brokers.add("trade_republic")

    if include_trading212:
        t212 = _collect_trading212(hass, include_paper_trading=include_paper_trading)
        if t212["discovered"]:
            brokers["trading_212"] = {
                "cash": round(t212["cash"], 2),
                "depot_value": round(t212["depot_value"], 2),
                "positions_count": len(t212["positions"]),
                "stale": any(bool(a.get("stale")) for a in t212["accounts"]),
            }
            total_cash += t212["cash"]
            total_depot += t212["depot_value"]
            all_positions.extend(t212["positions"])
            all_accounts.extend(t212["accounts"])
        elif t212.get("skipped_paper"):
            excluded_brokers.add("trading_212")

    alp = _collect_alpaca(hass, include_paper_trading=include_paper_trading)
    if alp["discovered"]:
        brokers["alpaca"] = {
            "cash": round(alp["cash"], 2),
            "depot_value": round(alp["depot_value"], 2),
            "positions_count": len(alp["positions"]),
            "stale": any(bool(a.get("stale")) for a in alp["accounts"]),
        }
        total_cash += alp["cash"]
        total_depot += alp["depot_value"]
        all_positions.extend(alp["positions"])
        all_accounts.extend(alp["accounts"])
    elif alp.get("skipped_paper"):
        excluded_brokers.add("alpaca")

    ff = _collect_finanzfluss(hass, include_paper_trading=include_paper_trading)
    if ff["discovered"]:
        brokers["finanzfluss"] = {
            "cash": round(ff["cash"], 2),
            "depot_value": round(ff["depot_value"], 2),
            "positions_count": len(ff["positions"]),
            "stale": any(bool(a.get("stale")) for a in ff["accounts"]),
        }
        total_cash += ff["cash"]
        total_depot += ff["depot_value"]
        exemption_limit += ff["exemption_limit"]
        exemption_used += ff["exemption_used"]
        all_positions.extend(ff["positions"])
        all_accounts.extend(ff["accounts"])
    elif ff.get("skipped_paper"):
        excluded_brokers.add("finanzfluss")

    return {
        "brokers": brokers,
        "positions": all_positions,
        "accounts": all_accounts,
        "excluded_brokers": sorted(excluded_brokers),
        "total_cash": round(total_cash, 2),
        "total_depot": round(total_depot, 2),
        "exemption_limit": round(exemption_limit, 2),
        "exemption_used": round(exemption_used, 2),
    }


async def async_discover_nginx_wealth_ui(
    hass: HomeAssistant, *, allow_supervisor_api: bool = False
) -> str | None:
    """Auto-discover an NGINX addon with wealth_ui enabled.

    Core ``SUPERVISOR_TOKEN`` requests to ``/addons/*`` are deprecated and will
    be removed in HA 2027.6.0, so Supervisor API probing is disabled by default.
    """
    if not allow_supervisor_api:
        return None
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return None
    headers = {"Authorization": f"Bearer {token}"}
    try:
        session = async_get_clientsession(hass)
        async with session.get(
            "http://supervisor/addons", headers=headers, timeout=5
        ) as resp:
            if resp.status != 200:
                return None
            addons_data = (await resp.json()).get("data", {}).get("addons", [])

        for addon in addons_data:
            slug = str(addon.get("slug") or "")
            if "nginx" not in slug.lower() or addon.get("state") != "started":
                continue
            async with session.get(
                f"http://supervisor/addons/{slug}/info", headers=headers, timeout=5
            ) as info_resp:
                if info_resp.status != 200:
                    continue
                info = (await info_resp.json()).get("data", {})
            wealth_cfg = info.get("options", {}).get("wealth_ui")
            if isinstance(wealth_cfg, dict) and wealth_cfg.get("enabled"):
                ingress_entry = str(info.get("ingress_entry") or "").rstrip("/")
                base_path = "/" + str(wealth_cfg.get("base_path") or "wealth").strip(
                    "/"
                )
                if ingress_entry:
                    rel_url = f"{ingress_entry}{base_path}/"
                    try:
                        base_url = get_url(hass, prefer_external=True).rstrip("/")
                        return f"{base_url}{rel_url}"
                    except NoURLAvailableError:
                        return f"homeassistant://navigate{rel_url}"
    except Exception as err:
        _LOGGER.debug("NGINX Wealth UI auto-discovery skipped: %s", err)
    return None
