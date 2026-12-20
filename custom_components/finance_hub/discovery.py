"""Auto-discovery adapter for external broker and finance integrations."""

from __future__ import annotations

import logging
import os
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url

_LOGGER = logging.getLogger(__name__)

_PAPER_MODE_VALUES = frozenset(
    {"paper", "demo", "sandbox", "virtual", "test", "simulated"}
)
_PAPER_TITLE_MARKERS = (
    "(paper)",
    "(demo)",
    "paper trading",
    "demo account",
    "sandbox",
)


def is_paper_trading_entry(entry: Any) -> bool:
    """Return True if a config entry represents a paper/demo/sandbox account."""
    if entry is None:
        return False
    data = getattr(entry, "data", None) or {}
    opts = getattr(entry, "options", None) or {}
    if not isinstance(data, dict):
        data = {}
    if not isinstance(opts, dict):
        opts = {}
    merged = {**data, **opts}

    for key in ("trading_mode", "environment", "mode", "account_type"):
        val = str(merged.get(key) or "").strip().lower()
        if val in _PAPER_MODE_VALUES:
            return True

    for flag in ("paper", "is_paper", "demo", "is_demo", "sandbox"):
        if merged.get(flag) is True:
            return True

    conn_type = str(data.get("connection_type") or "").strip().lower()
    if conn_type == "native_alpaca":
        raw_mode = str(merged.get("trading_mode") or "").strip().lower()
        if not raw_mode:
            # Alpaca defaults to paper trading when trading_mode is unset
            return True

    for url_key in ("base_url", "url", "api_url"):
        url_val = str(merged.get(url_key) or "").strip().lower()
        if "paper-api" in url_val or "demo.trading212" in url_val:
            return True

    title = str(getattr(entry, "title", "") or "").strip().lower()
    if any(marker in title for marker in _PAPER_TITLE_MARKERS):
        return True

    return False


def _get_field(obj: Any, *names: str, default: Any = None) -> Any:
    """Read a field from either a dict or an attribute-based object."""
    for name in names:
        if isinstance(obj, dict) and name in obj:
            val = obj[name]
            if val is not None:
                return val
        elif hasattr(obj, name):
            val = getattr(obj, name)
            if val is not None:
                return val
    return default


def _to_float(val: Any, default: float = 0.0) -> float:
    """Safely convert a value to float."""
    if val is None:
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _extract_coordinator(hass: HomeAssistant, domain: str, entry: Any) -> Any:
    """Locate coordinator instance from entry.runtime_data or hass.data."""
    runtime = getattr(entry, "runtime_data", None)
    if runtime is not None:
        return _get_field(runtime, "coordinator", default=runtime)
    domain_data = hass.data.get(domain)
    if isinstance(domain_data, dict):
        item = domain_data.get(entry.entry_id)
        if item is not None:
            return _get_field(item, "coordinator", default=item)
    return None


def _normalize_position(
    raw: Any,
    broker: str,
    fallback_id: str = "",
) -> dict[str, Any]:
    """Normalize a broker position/holding into a unified dict."""
    isin = str(_get_field(raw, "isin", "instrument_isin", default="") or "").strip()
    ticker = str(
        _get_field(raw, "ticker", "symbol", "short_name", default=fallback_id) or ""
    ).strip()
    name = str(
        _get_field(raw, "name", "instrument_name", "title", default=ticker or isin)
        or "Unknown"
    ).strip()
    quantity = _to_float(
        _get_field(raw, "quantity", "pieces", "shares", "size", default=0.0)
    )
    current_price = _to_float(
        _get_field(raw, "current_price", "currentPrice", "price", default=0.0)
    )
    market_value = _to_float(
        _get_field(
            raw,
            "market_value",
            "value",
            "total_value",
            "current_value",
            default=quantity * current_price,
        )
    )
    avg_buy = _to_float(
        _get_field(
            raw,
            "average_price",
            "averagePrice",
            "acquisition_price",
            "buy_price",
            "avg_cost",
            default=0.0,
        )
    )
    invested = _to_float(
        _get_field(
            raw,
            "invested",
            "cost_basis",
            "invested_amount",
            default=quantity * avg_buy if avg_buy > 0 else market_value,
        )
    )
    pnl_eur = _to_float(
        _get_field(
            raw,
            "profit_loss",
            "unrealized_pnl",
            "ppl",
            "pnl",
            default=market_value - invested,
        )
    )
    pnl_pct = _to_float(
        _get_field(
            raw,
            "profit_loss_percent",
            "pnl_percent",
            "result_percent",
            default=(pnl_eur / invested * 100.0) if invested > 0 else 0.0,
        )
    )
    daily_pnl_eur = _to_float(_get_field(raw, "daily_pnl", "daily_change", default=0.0))
    daily_pnl_pct = _to_float(
        _get_field(raw, "daily_pnl_percent", "daily_change_percent", default=0.0)
    )
    instrument_type = str(
        _get_field(raw, "instrument_type", "type", "asset_type", default="") or ""
    ).lower()

    return {
        "id": isin or ticker or name,
        "isin": isin,
        "ticker": ticker,
        "name": name,
        "broker": broker,
        "quantity": round(quantity, 6),
        "current_price": round(current_price, 4),
        "market_value": round(market_value, 2),
        "invested": round(invested, 2),
        "profit_loss": round(pnl_eur, 2),
        "profit_loss_percent": round(pnl_pct, 2),
        "daily_pnl": round(daily_pnl_eur, 2),
        "daily_pnl_percent": round(daily_pnl_pct, 2),
        "instrument_type": instrument_type,
        "currency": str(_get_field(raw, "currency", default="EUR") or "EUR"),
    }


def _collect_traderepublic(
    hass: HomeAssistant, *, include_paper_trading: bool = False
) -> dict[str, Any]:
    """Collect normalized data from active Trade Republic config entries."""
    result: dict[str, Any] = {
        "discovered": False,
        "skipped_paper": False,
        "cash": 0.0,
        "depot_value": 0.0,
        "invested": 0.0,
        "positions": [],
        "exemption_limit": 0.0,
        "exemption_used": 0.0,
        "accounts": [],
        "stale": False,
    }
    stale_flags: list[bool] = []
    from .const import CONF_CONNECTION_TYPE, CONNECTION_TYPE_TR_NATIVE, DOMAIN

    native_entries = [
        (DOMAIN, e)
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.disabled_by is None
        and e.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_TR_NATIVE
    ]
    legacy_entries = [
        ("traderepublic", e)
        for e in hass.config_entries.async_entries("traderepublic")
        if e.disabled_by is None
    ]
    all_tr = native_entries + legacy_entries
    if not all_tr:
        return result

    for ent_domain, entry in all_tr:
        if not include_paper_trading and is_paper_trading_entry(entry):
            result["skipped_paper"] = True
            continue
        coord = _extract_coordinator(hass, ent_domain, entry)
        data = getattr(coord, "data", None) if coord is not None else None
        if data is None:
            continue
        result["discovered"] = True
        entry_stale = (
            bool(data.get("stale", False)) if isinstance(data, dict) else False
        )
        stale_flags.append(entry_stale)
        cash = _to_float(_get_field(data, "available_cash", "cash", default=0.0))
        net_val = _to_float(_get_field(data, "net_value", "total_value", default=0.0))
        invested = _to_float(
            _get_field(data, "invested_capital", "invested", default=0.0)
        )
        ex_limit = _to_float(_get_field(data, "exemption_total", default=0.0))
        ex_used = _to_float(_get_field(data, "exemption_used", default=0.0))

        raw_holdings = _get_field(data, "holdings", "positions", default=[])
        if isinstance(raw_holdings, dict):
            iterable = list(raw_holdings.values())
        elif isinstance(raw_holdings, list):
            iterable = raw_holdings
        else:
            iterable = []

        positions = [_normalize_position(pos, "Trade Republic") for pos in iterable]
        depot_val = (
            sum(p["market_value"] for p in positions)
            if positions
            else max(0.0, net_val - cash)
        )

        interest_rate = _get_field(data, "interest_rate", "cash_interest_rate")
        if interest_rate is None and getattr(hass, "states", None) is not None:
            try:
                for st in hass.states.async_all("sensor"):
                    if (
                        "trade_republic" in st.entity_id
                        and "verrechnungskonto" in st.entity_id
                        and st.attributes.get("interest_rate") is not None
                    ):
                        interest_rate = st.attributes.get("interest_rate")
                        break
            except Exception:
                interest_rate = None

        result["cash"] += cash
        result["depot_value"] += depot_val
        result["invested"] += invested
        result["exemption_limit"] += ex_limit
        result["exemption_used"] += ex_used
        result["positions"].extend(positions)
        tr_account: dict[str, Any] = {
            "id": f"tr_cash_{entry.entry_id}",
            "name": f"{entry.title or 'Trade Republic'} Cash",
            "broker": "Trade Republic",
            "type": "cash",
            "provider": "native_traderepublic"
            if ent_domain == DOMAIN
            else "traderepublic",
            "online": getattr(coord, "last_update_success", True),
            "stale": entry_stale,
            "balance": round(cash, 2),
            "currency": "EUR",
        }
        if interest_rate is not None:
            tr_account["interest_rate"] = _to_float(interest_rate)
        result["accounts"].append(tr_account)
    if stale_flags:
        result["stale"] = all(stale_flags)
    return result


def _collect_trading212(
    hass: HomeAssistant, *, include_paper_trading: bool = False
) -> dict[str, Any]:
    """Collect normalized data from active Trading 212 config entries."""
    result: dict[str, Any] = {
        "discovered": False,
        "skipped_paper": False,
        "cash": 0.0,
        "depot_value": 0.0,
        "invested": 0.0,
        "positions": [],
        "accounts": [],
    }
    from .const import CONF_CONNECTION_TYPE, DOMAIN
    from .providers import CONNECTION_TYPE_TRADING212

    native_t212 = [
        (DOMAIN, e)
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.disabled_by is None
        and e.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_TRADING212
    ]
    legacy_t212 = [
        ("trading212", e)
        for e in hass.config_entries.async_entries("trading212")
        if e.disabled_by is None
    ]
    all_t212 = native_t212 + legacy_t212
    if not all_t212:
        return result

    for ent_domain, entry in all_t212:
        if not include_paper_trading and is_paper_trading_entry(entry):
            result["skipped_paper"] = True
            continue
        coord = _extract_coordinator(hass, ent_domain, entry)
        data = getattr(coord, "data", None) if coord is not None else None
        if data is None:
            continue
        result["discovered"] = True
        cash_free = _to_float(
            _get_field(data, "cash_available", "free_cash", default=0.0)
        )
        cash_pies = _to_float(_get_field(data, "cash_in_pies", default=0.0))
        cash = cash_free + cash_pies
        invested = _to_float(_get_field(data, "invested", default=0.0))
        total_val = _to_float(_get_field(data, "total_value", default=0.0))

        raw_positions = _get_field(data, "positions", default={})
        if isinstance(raw_positions, dict):
            items = list(raw_positions.items())
        elif isinstance(raw_positions, list):
            items = [("", p) for p in raw_positions]
        else:
            items = []

        positions = [
            _normalize_position(pos, "Trading 212", fallback_id=str(slug))
            for slug, pos in items
        ]
        depot_val = (
            sum(p["market_value"] for p in positions)
            if positions
            else max(0.0, total_val - cash)
        )

        result["cash"] += cash
        result["depot_value"] += depot_val
        result["invested"] += invested
        result["positions"].extend(positions)
        result["accounts"].append(
            {
                "id": f"t212_cash_{entry.entry_id}",
                "name": f"{entry.title or 'Trading 212'} Cash",
                "broker": "Trading 212",
                "type": "cash",
                "provider": "native_trading212"
                if ent_domain == DOMAIN
                else "trading212",
                "online": getattr(coord, "last_update_success", True),
                "stale": bool(data.get("stale", False))
                if isinstance(data, dict)
                else False,
                "balance": round(cash, 2),
                "currency": "EUR",
            }
        )
    return result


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
