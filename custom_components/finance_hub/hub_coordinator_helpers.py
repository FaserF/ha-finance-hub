"""Helper routines for FinTSPortfolioHubCoordinator aggregation and DB sync."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_CONNECTION_TYPE,
    CONF_MARIADB_DATABASE,
    CONF_MARIADB_ENABLED,
    CONF_MARIADB_HOST,
    CONF_MARIADB_PASSWORD,
    CONF_MARIADB_PORT,
    CONF_MARIADB_USER,
    CONNECTION_TYPE_HUB,
    DEFAULT_MARIADB_DATABASE,
    DEFAULT_MARIADB_HOST,
    DEFAULT_MARIADB_PORT,
    DEFAULT_MARIADB_USER,
    DOMAIN,
)
from .discovery import is_paper_trading_entry
from .local_db import async_sync_local_db
from .mariadb_sync import async_sync_mariadb
from .plus_features import compute_yield_and_tax_summary
from .provider_cache import ProviderCacheManager
from .providers import CONNECTION_TYPE_MONEYMANAGER
from .providers.moneymanager import (
    extract_moneymanager_accounts,
    extract_moneymanager_transactions,
)

_LOGGER = logging.getLogger(__name__)

ECB_DE_HICP_URL = (
    "https://data-api.ecb.europa.eu/service/data/ICP/"
    "M.DE.N.000000.4.ANR?lastNObservations=1&format=jsondata"
)
ECB_DEPOSIT_RATE_URL = (
    "https://data-api.ecb.europa.eu/service/data/FM/"
    "B.U2.EUR.4F.KR.DFR.LEV?lastNObservations=1&format=jsondata"
)
INFLATION_CACHE_TTL = timedelta(days=7)

_KV_KEYS = (
    "provider_lkg_cache",
    "ai_insights",
    "quarantine_queue",
    "financial_goals",
    "recurring_rules",
    "position_tags",
    "safe_to_spend_config",
    "contracts_meta",
    "reimbursements",
    "transfer_pairs",
    "rejected_transfer_pairs",
    "hidden_merchants",
    "life_areas",
    "tax_overrides",
    "hidden_accounts",
    "reviewed_tx_ids",
    "snapshot_migration_version",
    "ff_backfill_last_run",
    "ecb_deposit_cache",
    "interest_rate_overrides",
    "sent_cancel_alerts",
)


async def async_fetch_ecb_rate(hass: HomeAssistant, url: str) -> float | None:
    """Fetch the latest single observation from an ECB SDMX JSON endpoint."""
    try:
        session = async_get_clientsession(hass)
        async with session.get(url, timeout=10) as resp:
            if resp.status == 200:
                payload = await resp.json()
                series = payload["dataSets"][0]["series"]
                first_series = next(iter(series.values()))
                obs = first_series["observations"]
                latest_key = sorted(obs.keys(), key=int)[-1]
                return round(float(obs[latest_key][0]), 2)
    except Exception as err:
        _LOGGER.debug("Failed to fetch ECB rate from %s: %s", url, err)
    return None


def hydrate_store_from_db(store_data: dict[str, Any], loaded: dict[str, Any]) -> None:
    """Merge persisted DB snapshot rows into the in-memory history store."""
    for bucket in (
        "transactions",
        "snapshots",
        "manual_accounts",
        "budgets",
        "asset_overrides",
    ):
        for key, val in (loaded.get(bucket) or {}).items():
            store_data[bucket].setdefault(key, val)
    existing_pats = {r.get("pattern") for r in store_data["category_rules"]}
    for rule in loaded.get("category_rules") or []:
        if rule.get("pattern") not in existing_pats:
            store_data["category_rules"].append(rule)
    for kv_k in _KV_KEYS:
        if kv_k in loaded and not store_data.get(kv_k):
            store_data[kv_k] = loaded[kv_k]
    if isinstance(loaded.get("inflation_cache"), dict) and not store_data.get("inflation_cache"):
        store_data["inflation_cache"] = loaded["inflation_cache"]
    if isinstance(loaded.get("interest_rate_overrides"), dict):
        overrides = store_data.setdefault("interest_rate_overrides", {})
        for key, val in loaded["interest_rate_overrides"].items():
            overrides.setdefault(key, val)
    if isinstance(loaded.get("exclusions"), list) and not store_data.get("exclusions"):
        store_data["exclusions"] = loaded["exclusions"]


def collect_fints_and_mm_data(
    domain_data: dict[str, Any],
    bank_coords: list[tuple[str, Any]],
    excluded_ids: set[str],
    include_paper: bool,
    cache_mgr: ProviderCacheManager,
    history_store: Any,
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    set[str],
    set[str],
    list[dict[str, Any]],
]:
    """Aggregate MoneyManager, FinTS accounts, holdings, own IBANs/names, and transactions."""
    merged_accounts: dict[str, dict[str, Any]] = {}
    merged_holdings: dict[str, dict[str, Any]] = {}
    own_ibans: set[str] = set()
    own_names: set[str] = set()
    mm_transactions: list[dict[str, Any]] = []

    for entry_id, coord in domain_data.items():
        if entry_id.startswith("_") or entry_id in excluded_ids:
            continue
        if getattr(coord, "connection_type", None) != CONNECTION_TYPE_MONEYMANAGER:
            continue
        mm_data = getattr(coord, "data", None) or {}
        if not mm_data:
            continue
        mm_transactions.extend(extract_moneymanager_transactions(mm_data))
        for mm_acc in extract_moneymanager_accounts(mm_data):
            acc_name_low = mm_acc["name"].lower()
            if any(
                kw in acc_name_low
                for kw in ("bargeld", "cash", "wallet", "kreditkarte", "credit")
            ):
                merged_accounts[f"{entry_id}_{mm_acc['name']}"] = mm_acc

    for entry_id, coord in bank_coords:
        if entry_id in excluded_ids:
            continue
        coord_entry = getattr(coord, "entry", None) or getattr(
            coord, "config_entry", None
        )
        if not include_paper and is_paper_trading_entry(coord_entry):
            continue
        entry_title = (
            getattr(coord_entry, "title", None) if coord_entry is not None else None
        )
        bank_label = str(
            entry_title or getattr(coord, "connection_type", None) or entry_id
        )
        coord_data = cache_mgr.resolve_fints_entry(entry_id, bank_label, coord)
        if not coord_data:
            continue
        bank_name = str(
            coord_data.get("bank_name")
            or entry_title
            or getattr(coord, "connection_type", None)
            or "Finance Hub"
        )
        account_names: dict[str, Any] = {}
        if coord_entry is not None:
            account_names = {
                **(coord_entry.data.get("account_names") or {}),
                **(coord_entry.options.get("account_names") or {}),
            }
        raw_accounts = coord_data.get("accounts")
        if isinstance(raw_accounts, dict):
            acc_items = list(raw_accounts.items())
        elif isinstance(raw_accounts, list):
            acc_items = [
                (
                    str(a.get("iban") or a.get("id") or a.get("name") or f"acc_{idx}"),
                    a,
                )
                for idx, a in enumerate(raw_accounts)
                if isinstance(a, dict)
            ]
        else:
            acc_items = []
        for acc_key, acc in acc_items:
            if not isinstance(acc, dict):
                continue
            iban = str(acc.get("iban") or acc_key or "").replace(" ", "").upper()
            if iban:
                own_ibans.add(iban)
            owner = str(acc.get("owner_name") or "").strip()
            if owner:
                own_names.add(owner)
            merged_key = f"{entry_id}_{acc_key}"
            display_name = account_names.get(acc_key) or account_names.get(iban)
            merged_accounts[merged_key] = {
                **acc,
                "bank_name": str(acc.get("bank_name") or bank_name),
                "connection_type": getattr(coord, "connection_type", "fints"),
                **({"display_name": str(display_name)} if display_name else {}),
            }
            txs = acc.get("transactions") or []
            if txs:
                history_store.upsert_transactions(iban or acc_key, txs, source="fints")
        raw_holdings = coord_data.get("holdings_accounts")
        if isinstance(raw_holdings, dict):
            for dep_key, dep in raw_holdings.items():
                if isinstance(dep, dict):
                    merged_holdings[f"{entry_id}_{dep_key}"] = {
                        **dep,
                        "bank_name": bank_name,
                    }

    for manual_acc in history_store.data.get("manual_accounts", {}).values():
        m_iban = str(manual_acc.get("iban") or "").replace(" ", "").upper()
        if m_iban:
            own_ibans.add(m_iban)

    return merged_accounts, merged_holdings, own_ibans, own_names, mm_transactions


def apply_display_name_map(portfolio: dict[str, Any], name_map: dict[str, str]) -> None:
    """Apply HTML-unescaped resolved display names to portfolio positions in place."""
    import html

    for pos in portfolio.get("all_positions", []):
        if pos.get("name"):
            pos["name"] = html.unescape(str(pos["name"])).strip()
        if pos.get("display_name"):
            pos["display_name"] = html.unescape(str(pos["display_name"])).strip()
        p_isin = str(pos.get("isin") or "").strip().upper()
        if name_map and p_isin and p_isin in name_map:
            clean_nm = html.unescape(name_map[p_isin]).strip()
            if pos.get("name") and pos.get("name") != clean_nm:
                pos.setdefault("raw_name", pos["name"])
            pos["display_name"] = clean_nm
            pos["name"] = clean_nm


def apply_fx_to_foreign_positions(
    portfolio: dict[str, Any], fx_rates: dict[str, float]
) -> None:
    """Convert multi-position foreign-currency market values to EUR while keeping PnL consistent."""
    for pos in portfolio.get("all_positions", []):
        native_curr = str(pos.get("native_currency") or "").upper()
        if not native_curr or native_curr == "EUR":
            continue
        if abs(float(pos.get("market_value") or 0.0) - float(pos.get("invested") or 0.0) - float(pos.get("profit_loss") or 0.0)) < 0.02:
            continue
        rate = (
            (fx_rates.get("GBP", 0.85) or 0.85) * 100.0
            if native_curr == "GBX"
            else (fx_rates.get(native_curr, 1.0) or 1.0)
        )
        qty = float(pos.get("quantity") or 0.0)
        native_px = float(pos.get("native_current_price") or 0.0)
        if qty > 0 and native_px > 0 and rate > 0:
            mv_eur = round((qty * native_px) / rate, 2)
            pnl_eur = round(float(pos.get("profit_loss") or 0.0), 2)
            pos["market_value"] = mv_eur
            pos["current_price"] = round(native_px / rate, 4)
            pos["invested"] = round(mv_eur - pnl_eur, 2)
            if pos["invested"] > 0:
                pos["profit_loss_percent"] = round((pnl_eur / pos["invested"]) * 100.0, 2)


def compute_portfolio_daily_pnl(portfolio: dict[str, Any]) -> None:
    """Aggregate daily_pnl and daily_pnl_percent across all portfolio positions."""
    positions = portfolio.get("all_positions") or []
    daily_pnl = round(sum(float(p.get("daily_pnl") or 0.0) for p in positions), 2)
    total_mv = sum(float(p.get("market_value") or 0.0) for p in positions)
    prev_mv = total_mv - daily_pnl
    portfolio["daily_pnl"] = daily_pnl
    portfolio["daily_pnl_percent"] = (
        round((daily_pnl / prev_mv) * 100.0, 2) if prev_mv > 0 else 0.0
    )


def enrich_empty_psd2_transactions(
    all_txs: list[dict[str, Any]],
    domain_data: dict[str, Any],
) -> None:
    """Cross-enrich empty PSD2 transactions from TR native timeline & flag incomplete metadata."""
    tr_timeline: list[dict[str, Any]] = []
    for key, coord in domain_data.items():
        if str(key).startswith("_"):
            continue
        cdata = getattr(coord, "data", None)
        if isinstance(cdata, dict) and isinstance(cdata.get("recent_transactions"), list):
            tr_timeline.extend(
                item for item in cdata["recent_transactions"] if isinstance(item, dict)
            )
    for tx in all_txs:
        if not isinstance(tx, dict):
            continue
        if not str(tx.get("tx_id") or "").strip():
            tx["tx_id"] = str(tx.get("id") or "")
        if str(tx.get("purpose") or "").strip() or str(tx.get("applicant_name") or "").strip():
            continue
        tx_date_s = str(tx.get("date") or "")[:10]
        tx_amt = float(tx.get("amount") or 0.0)
        matched = None
        if tr_timeline and len(tx_date_s) == 10:
            try:
                t_dt = datetime.fromisoformat(tx_date_s).date()
                for item in tr_timeline:
                    i_amt = float(item.get("amount") or 0.0)
                    ts_raw = str(item.get("timestamp") or "")[:10]
                    if abs(i_amt - tx_amt) > 0.01 or len(ts_raw) != 10:
                        continue
                    i_dt = datetime.fromisoformat(ts_raw).date()
                    if abs((t_dt - i_dt).days) <= 2:
                        matched = item
                        break
            except ValueError:
                matched = None
        if matched is not None:
            title = str(matched.get("title") or "").strip()
            subtitle = str(matched.get("subtitle") or "").strip()
            if title:
                tx["applicant_name"] = title
            if subtitle:
                tx["purpose"] = subtitle
            if not tx.get("purpose") and title:
                tx["purpose"] = title
            tx["enriched_from"] = "traderepublic_timeline"
            continue
        curr = str(tx.get("currency") or "EUR").upper()
        direction = "Credit" if tx_amt >= 0 else "Debit"
        tx["description"] = f"Bank {direction} ({tx_amt:+.2f} {curr})"
        tx["metadata_incomplete"] = True


def update_hub_device_metadata(hass: HomeAssistant) -> None:
    """Ensure the central Hub device registry entry has current metadata and deep link."""
    hub_entry_id = next(
        (
            e.entry_id
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.disabled_by is None
            and e.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB
        ),
        None,
    )
    hub_config_url = (
        f"homeassistant://navigate/finance-hub?tab=settings&config_entry={hub_entry_id}"
        if hub_entry_id
        else "homeassistant://navigate/finance-hub?tab=settings"
    )
    dev_reg = dr.async_get(hass)
    devices = dev_reg.async_get_devices(identifiers={(DOMAIN, "portfolio_hub")})
    for device in devices:
        if (
            device.name != "Finance & Banking Hub"
            or device.manufacturer != "FaserF"
            or device.model != "Finance & Banking Hub"
            or device.configuration_url != hub_config_url
        ):
            try:
                dev_reg.async_update_device(
                    device.id,
                    name="Finance & Banking Hub",
                    manufacturer="FaserF",
                    model="Finance & Banking Hub",
                    configuration_url=hub_config_url,
                )
            except Exception as err:
                _LOGGER.debug("Could not update Hub device metadata: %s", err)


async def async_run_hub_db_sync(
    hass: HomeAssistant,
    options: dict[str, Any],
    history_store: Any,
    portfolio: dict[str, Any],
    all_txs: list[dict[str, Any]],
    own_ibans: set[str],
    own_names: set[str],
    retention_days: int,
    can_record_today: bool,
) -> None:
    """Persist aggregated hub state to MariaDB or local SQLite database."""
    try:
        if options.get(CONF_MARIADB_ENABLED, False):
            await async_sync_mariadb(
                hass,
                host=str(options.get(CONF_MARIADB_HOST, DEFAULT_MARIADB_HOST)),
                port=int(options.get(CONF_MARIADB_PORT, DEFAULT_MARIADB_PORT)),
                database=str(
                    options.get(CONF_MARIADB_DATABASE, DEFAULT_MARIADB_DATABASE)
                ),
                user=str(options.get(CONF_MARIADB_USER, DEFAULT_MARIADB_USER)),
                password=str(options.get(CONF_MARIADB_PASSWORD, "")),
                portfolio=portfolio,
                transactions=all_txs,
                own_ibans=own_ibans,
                own_names=own_names,
                manual_accounts=history_store.data.get("manual_accounts", {}),
                category_rules=history_store.data.get("category_rules", []),
                budgets=history_store.data.get("budgets", {}),
                asset_overrides=history_store.data.get("asset_overrides", {}),
                inflation_cache=history_store.data.get("inflation_cache"),
                extra_kv={k: history_store.data.get(k) for k in _KV_KEYS},
                exclusions=list(history_store.data.get("exclusions") or []),
                repaired_snapshots=history_store.data.get("snapshots", {}),
                retention_days=retention_days,
                record_today_snapshot=can_record_today,
            )
        else:
            await async_sync_local_db(
                hass,
                portfolio=portfolio,
                transactions=all_txs,
                own_ibans=own_ibans,
                own_names=own_names,
                manual_accounts=history_store.data.get("manual_accounts", {}),
                category_rules=history_store.data.get("category_rules", []),
                budgets=history_store.data.get("budgets", {}),
                asset_overrides=history_store.data.get("asset_overrides", {}),
                inflation_cache=history_store.data.get("inflation_cache"),
                extra_kv={k: history_store.data.get(k) for k in _KV_KEYS},
                exclusions=list(history_store.data.get("exclusions") or []),
                repaired_snapshots=history_store.data.get("snapshots", {}),
                retention_days=retention_days,
                record_today_snapshot=can_record_today,
            )
    except Exception as err:
        _LOGGER.warning("Background DB sync failed: %s", err)


def compute_yield_by_range(all_txs: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute yield and tax summaries across standard dashboard ranges."""
    now_utc = datetime.now(UTC)
    range_cutoffs = {
        "1D": (now_utc - timedelta(days=1)).strftime("%Y-%m-%d"),
        "7D": (now_utc - timedelta(days=7)).strftime("%Y-%m-%d"),
        "30D": (now_utc - timedelta(days=30)).strftime("%Y-%m-%d"),
        "90D": (now_utc - timedelta(days=90)).strftime("%Y-%m-%d"),
        "YTD": f"{now_utc.year}-01-01",
        "1Y": (now_utc - timedelta(days=365)).strftime("%Y-%m-%d"),
        "MAX": None,
    }
    return {
        r_key: compute_yield_and_tax_summary(all_txs, since_date=cutoff)
        for r_key, cutoff in range_cutoffs.items()
    }
