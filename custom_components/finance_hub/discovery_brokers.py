"""Per-broker collectors for external integration auto-discovery."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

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


_T212_SUFFIX_CURRENCIES: tuple[tuple[str, str], ...] = (
    ("_US_EQ", "USD"),
    ("_UK_EQ", "GBP"),
    ("_CH_EQ", "CHF"),
    ("_CA_EQ", "CAD"),
    ("_DE_EQ", "EUR"),
    ("_NL_EQ", "EUR"),
    ("_FR_EQ", "EUR"),
    ("_ES_EQ", "EUR"),
    ("_IT_EQ", "EUR"),
)


def _infer_t212_currency(raw: Any, ticker: str) -> str:
    explicit = str(_get_field(raw, "currency", "currencyCode", default="") or "").upper()
    if explicit:
        return explicit
    tk = ticker.upper()
    for sfx, curr in _T212_SUFFIX_CURRENCIES:
        if tk.endswith(sfx):
            return curr
    return "EUR"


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
    from .const import (
        CONF_CONNECTION_TYPE,
        CONF_TR_INTEREST_RATE,
        CONNECTION_TYPE_TR_NATIVE,
        DOMAIN,
    )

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

        tr_prov = "native_traderepublic" if ent_domain == DOMAIN else "traderepublic"
        positions = [
            {**_normalize_position(pos, "Trade Republic"), "provider": tr_prov}
            for pos in iterable
        ]
        # Legacy cache recovery: single holding without invested/pnl uses top-level invested_capital
        if len(positions) == 1 and invested > 0:
            p0 = positions[0]
            if (
                abs(float(p0.get("profit_loss") or 0.0)) < 1e-9
                and abs(float(p0.get("invested") or 0.0) - float(p0.get("market_value") or 0.0)) < 0.02
            ):
                mv0 = float(p0.get("market_value") or 0.0)
                p0["invested"] = round(invested, 2)
                p0["profit_loss"] = round(mv0 - invested, 2)
                p0["profit_loss_percent"] = round(((mv0 - invested) / invested) * 100.0, 2)
        depot_val = (
            sum(p["market_value"] for p in positions)
            if positions
            else max(0.0, net_val - cash)
        )

        entry_opts = getattr(entry, "options", None) or {}
        entry_data = getattr(entry, "data", None) or {}
        cfg_rate = entry_opts.get(
            CONF_TR_INTEREST_RATE, entry_data.get(CONF_TR_INTEREST_RATE)
        )
        if isinstance(cfg_rate, str) and cfg_rate.strip().lower() in ("ecb", "auto"):
            interest_rate: Any = "ecb"
        else:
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
            tr_account["interest_rate"] = (
                "ecb" if interest_rate == "ecb" else _to_float(interest_rate)
            )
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

        acct_currency = str(_get_field(data, "currency", default="EUR") or "EUR").upper()
        t212_prov = "native_trading212" if ent_domain == DOMAIN else "trading212"
        positions = []
        for slug, pos in items:
            norm = _normalize_position(pos, "Trading 212", fallback_id=str(slug))
            norm["provider"] = t212_prov
            native_curr = _infer_t212_currency(pos, norm.get("ticker") or "")
            raw_ppl = _get_field(pos, "ppl", "profit_loss", "unrealized_pnl")
            if native_curr != acct_currency:
                norm["native_currency"] = native_curr
                norm["native_current_price"] = norm.get("current_price")
                norm["currency"] = acct_currency
            if len(items) == 1 and invested > 0 and raw_ppl is not None:
                ppl_val = round(_to_float(raw_ppl), 2)
                inv_eur = round(invested, 2)
                mv_eur = round(inv_eur + ppl_val, 2)
                qty = float(norm.get("quantity") or 0.0)
                norm["invested"] = inv_eur
                norm["profit_loss"] = ppl_val
                norm["profit_loss_percent"] = round((ppl_val / inv_eur) * 100.0, 2)
                norm["market_value"] = mv_eur
                norm["currency"] = acct_currency
                if qty > 0:
                    norm["current_price"] = round(mv_eur / qty, 4)
            elif raw_ppl is not None and native_curr == acct_currency:
                ppl_val = round(_to_float(raw_ppl), 2)
                norm["profit_loss"] = ppl_val
                norm["invested"] = round(float(norm.get("market_value") or 0.0) - ppl_val, 2)
                inv = float(norm["invested"])
                if inv > 0:
                    norm["profit_loss_percent"] = round((ppl_val / inv) * 100.0, 2)
            positions.append(norm)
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
