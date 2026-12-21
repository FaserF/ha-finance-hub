"""Central Wealth & Portfolio Hub coordinator aggregating all FinTS & external brokers."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .analytics import compute_auto_budgets, compute_cashflow_analytics
from .const import (
    CONF_AMORTIZE_ANNUAL_IN_STATS,
    CONF_CONNECTION_TYPE,
    CONF_DESTATIS_API_TOKEN,
    CONF_DISCOVER_TRADEREPUBLIC,
    CONF_DISCOVER_TRADING212,
    CONF_FF_BACKFILL_ENABLED,
    CONF_INCLUDE_PAPER_TRADING,
    CONF_INFLATION_MODE,
    CONF_INFLATION_RATE,
    CONF_MACRO_SCAN_INTERVAL_DAYS,
    CONF_MARIADB_DATABASE,
    CONF_MARIADB_ENABLED,
    CONF_MARIADB_HOST,
    CONF_MARIADB_PASSWORD,
    CONF_MARIADB_PORT,
    CONF_MARIADB_USER,
    CONF_RETENTION_DAYS,
    CONNECTION_TYPE_HUB,
    DEFAULT_INCLUDE_PAPER_TRADING,
    DEFAULT_INFLATION_MODE,
    DEFAULT_INFLATION_RATE,
    DEFAULT_MACRO_SCAN_INTERVAL_DAYS,
    DEFAULT_MARIADB_DATABASE,
    DEFAULT_MARIADB_HOST,
    DEFAULT_MARIADB_PORT,
    DEFAULT_MARIADB_USER,
    DEFAULT_RETENTION_DAYS,
    DOMAIN,
)
from .dedup import deduplicate_transactions
from .discovery import discover_external_brokers, is_paper_trading_entry
from .history_backfill import (
    async_build_yahoo_portfolio_history,
    backfill_historical_snapshots,
    merge_backfill_monthly_series,
)
from .history_store import FinTSHistoryStore
from .local_db import async_load_history_from_local_db, async_sync_local_db
from .macro_client import MacroDataClient
from .mariadb_sync import async_load_history_from_mariadb, async_sync_mariadb
from .moneymanager_sync import (
    compute_multi_year_summary,
    materialize_recurring_transactions,
)
from .plus_features import (
    compute_plus_analytics,
    compute_portfolio_breakdown,
    compute_yield_and_tax_summary,
)
from .portfolio import compute_portfolio_analytics
from .provider_cache import ProviderCacheManager, repair_corrupted_snapshots
from .providers import CONNECTION_TYPE_FINANZFLUSS, CONNECTION_TYPE_MONEYMANAGER
from .providers.moneymanager import (
    extract_moneymanager_accounts,
    extract_moneymanager_transactions,
)
from .xray import FinTSXRayEngine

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

HUB_COORDINATOR_KEY = "_hub_coordinator"
HUB_ENTITIES_ADDED_KEY = "_hub_entities_added"
CONF_INCLUDED_FINTS_ENTRIES = "included_fints_entries"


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


class FinTSPortfolioHubCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Central coordinator aggregating all FinTS banks, external brokers, and manual accounts."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the central portfolio hub coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_portfolio_hub",
        )
        self.history_store = FinTSHistoryStore(hass, "portfolio_hub")
        self.xray_engine = FinTSXRayEngine(hass)
        self.macro_client = MacroDataClient(hass)
        self._mariadb_hydrated = False

    def _get_bank_coordinators(self) -> list[tuple[str, Any]]:
        """Return all active per-bank FinTSDataUpdateCoordinator instances."""
        domain_data = self.hass.data.get(DOMAIN, {})
        return [
            (entry_id, coord)
            for entry_id, coord in domain_data.items()
            if not entry_id.startswith("_") and hasattr(coord, "client")
        ]

    def _get_hub_options(self) -> dict[str, Any]:
        """Read hub aggregation options from the Hub config entry (with fallback)."""
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if (
                entry.disabled_by is None
                and entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB
            ):
                return dict(entry.options or {})
        for _, coord in self._get_bank_coordinators():
            if hasattr(coord, "entry") and coord.entry.options:
                return dict(coord.entry.options)
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.options:
                return dict(entry.options)
        return {}

    async def _async_get_cached_ecb_rate(
        self,
        cache_key: str,
        url: str,
        source_label: str,
        fallback_rate: float,
    ) -> tuple[float, str]:
        """Fetch an ECB rate with 7-day history_store cache."""
        cache = self.history_store.data.get(cache_key)
        now = datetime.now(UTC)
        if isinstance(cache, dict) and "rate" in cache and "fetched_at" in cache:
            try:
                fetched_at = datetime.fromisoformat(str(cache["fetched_at"]))
                if now - fetched_at < INFLATION_CACHE_TTL:
                    return float(cache["rate"]), str(
                        cache.get("source") or f"{source_label} (cached)"
                    )
            except (TypeError, ValueError) as err:
                _LOGGER.debug("Invalid %s cache timestamp: %s", cache_key, err)

        rate = await async_fetch_ecb_rate(self.hass, url)
        if rate is not None:
            self.history_store.data[cache_key] = {
                "rate": rate,
                "fetched_at": now.isoformat(),
                "source": source_label,
            }
            return rate, source_label

        if isinstance(cache, dict) and "rate" in cache:
            return float(cache["rate"]), f"{source_label} (stale cache)"
        return fallback_rate, "fallback"

    async def _async_get_inflation_rate(
        self, options: dict[str, Any]
    ) -> tuple[float, str]:
        """Resolve annual inflation rate from ECB API (auto, 7d cache) or manual config."""
        mode = str(options.get(CONF_INFLATION_MODE, DEFAULT_INFLATION_MODE))
        manual_rate = float(options.get(CONF_INFLATION_RATE, DEFAULT_INFLATION_RATE))
        if mode == "manual":
            return manual_rate, "manual"
        return await self._async_get_cached_ecb_rate(
            "inflation_cache", ECB_DE_HICP_URL, "ECB (DE HICP)", manual_rate
        )

    async def async_refresh_macro(self, *, force: bool = False) -> dict[str, Any]:
        """Fetch or return cached macroeconomic indicators from ECB/Bundesbank/Eurostat/Destatis."""
        options = self._get_hub_options()
        refresh_days = int(
            options.get(CONF_MACRO_SCAN_INTERVAL_DAYS, DEFAULT_MACRO_SCAN_INTERVAL_DAYS)
            or DEFAULT_MACRO_SCAN_INTERVAL_DAYS
        )
        destatis_token = str(options.get(CONF_DESTATIS_API_TOKEN, "") or "")
        return await self.macro_client.async_get_macro_data(
            refresh_days=refresh_days,
            destatis_token=destatis_token,
            force_refresh=force,
        )

    async def _async_get_ecb_deposit_rate(self) -> float:
        """Resolve current ECB Deposit Facility Rate (used e.g. for Trade Republic)."""
        rate, _ = await self._async_get_cached_ecb_rate(
            "ecb_deposit_cache", ECB_DEPOSIT_RATE_URL, "ECB Deposit Rate", 0.0
        )
        return rate

    async def async_recompute(self) -> dict[str, Any]:
        """Aggregate all FinTS entries, external brokers, and stored history."""
        await self.history_store.async_load()
        options = self._get_hub_options()
        mariadb_on = bool(options.get(CONF_MARIADB_ENABLED, False))
        retention_days = int(
            options.get(CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS) or 0
        )
        self.history_store.unlimited = True
        self.history_store.retention_days = retention_days
        if not self._mariadb_hydrated:
            self._mariadb_hydrated = True
            loaded = (
                await async_load_history_from_mariadb(
                    self.hass,
                    host=str(options.get(CONF_MARIADB_HOST, DEFAULT_MARIADB_HOST)),
                    port=int(options.get(CONF_MARIADB_PORT, DEFAULT_MARIADB_PORT)),
                    database=str(
                        options.get(CONF_MARIADB_DATABASE, DEFAULT_MARIADB_DATABASE)
                    ),
                    user=str(options.get(CONF_MARIADB_USER, DEFAULT_MARIADB_USER)),
                    password=str(options.get(CONF_MARIADB_PASSWORD, "")),
                )
                if mariadb_on
                else await async_load_history_from_local_db(self.hass)
            )
            if isinstance(loaded, dict):
                for tx_id, tx_val in (loaded.get("transactions") or {}).items():
                    self.history_store.data["transactions"].setdefault(tx_id, tx_val)
                for snap_dt, snap_val in (loaded.get("snapshots") or {}).items():
                    self.history_store.data["snapshots"].setdefault(snap_dt, snap_val)
                for aid, acc_val in (loaded.get("manual_accounts") or {}).items():
                    self.history_store.data["manual_accounts"].setdefault(aid, acc_val)
                for k, v in (loaded.get("budgets") or {}).items():
                    self.history_store.data["budgets"].setdefault(k, v)
                for k, v in (loaded.get("asset_overrides") or {}).items():
                    self.history_store.data["asset_overrides"].setdefault(k, v)
                existing_pats = {
                    r.get("pattern") for r in self.history_store.data["category_rules"]
                }
                for r in loaded.get("category_rules") or []:
                    if r.get("pattern") not in existing_pats:
                        self.history_store.data["category_rules"].append(r)
                for kv_k in (
                    "provider_lkg_cache",
                    "ai_insights",
                    "quarantine_queue",
                    "financial_goals",
                    "recurring_rules",
                    "position_tags",
                    "safe_to_spend_config",
                ):
                    if kv_k in loaded and not self.history_store.data.get(kv_k):
                        self.history_store.data[kv_k] = loaded[kv_k]
                if isinstance(
                    loaded.get("exclusions"), list
                ) and not self.history_store.data.get("exclusions"):
                    self.history_store.data["exclusions"] = loaded["exclusions"]

        cache_mgr = ProviderCacheManager(self.history_store.data)
        repair_corrupted_snapshots(
            self.history_store.data.setdefault("snapshots", {}),
            store_data=self.history_store.data,
        )
        bank_coords = self._get_bank_coordinators()
        excluded_ids: set[str] = set(options.get("excluded_fints_entries") or [])
        include_paper = bool(
            options.get(CONF_INCLUDE_PAPER_TRADING, DEFAULT_INCLUDE_PAPER_TRADING)
        )

        merged_accounts: dict[str, dict[str, Any]] = {}
        merged_holdings: dict[str, dict[str, Any]] = {}
        own_ibans: set[str] = set()
        own_names: set[str] = set()
        mm_transactions: list[dict[str, Any]] = []

        # Collect supplemental MoneyManager coordinators separately (lowest priority)
        domain_data = self.hass.data.get(DOMAIN, {})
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
                # Only include non-bank supplemental accounts (cash/wallet/credit card)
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
                        str(
                            a.get("iban")
                            or a.get("id")
                            or a.get("name")
                            or f"acc_{idx}"
                        ),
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
                    self.history_store.upsert_transactions(
                        iban or acc_key, txs, source="fints"
                    )
            raw_holdings = coord_data.get("holdings_accounts")
            if isinstance(raw_holdings, dict):
                for dep_key, dep in raw_holdings.items():
                    if isinstance(dep, dict):
                        merged_holdings[f"{entry_id}_{dep_key}"] = {
                            **dep,
                            "bank_name": bank_name,
                        }

        for manual_acc in self.history_store.data.get("manual_accounts", {}).values():
            m_iban = str(manual_acc.get("iban") or "").replace(" ", "").upper()
            if m_iban:
                own_ibans.add(m_iban)

        external_data = cache_mgr.resolve_external_brokers(
            discover_external_brokers(
                self.hass,
                include_traderepublic=bool(
                    options.get(CONF_DISCOVER_TRADEREPUBLIC, True)
                ),
                include_trading212=bool(options.get(CONF_DISCOVER_TRADING212, True)),
                include_paper_trading=include_paper,
            )
        )

        macro_data = await self.async_refresh_macro(force=False)
        macro_vals = macro_data.get("values") or {}
        macro_sources = macro_data.get("sources") or {}

        if (
            options.get(CONF_INFLATION_MODE, DEFAULT_INFLATION_MODE) == "auto"
            and macro_vals.get("de_inflation_rate") is not None
        ):
            inflation_rate = float(macro_vals["de_inflation_rate"])
            inflation_source = str(
                macro_sources.get("de_inflation_rate") or "Eurostat/ECB (DE HICP)"
            )
        else:
            inflation_rate, inflation_source = await self._async_get_inflation_rate(
                options
            )

        ecb_deposit_rate = (
            float(macro_vals["ecb_deposit_rate"])
            if macro_vals.get("ecb_deposit_rate") is not None
            else await self._async_get_ecb_deposit_rate()
        )
        await self.xray_engine._ensure_loaded()
        xray_names = self.xray_engine.get_cached_display_names()
        portfolio = compute_portfolio_analytics(
            fints_accounts=merged_accounts,
            fints_holdings_accounts=merged_holdings,
            external_data=external_data,
            manual_accounts=self.history_store.data.get("manual_accounts", {}),
            asset_overrides=self.history_store.data.get("asset_overrides", {}),
            interest_rate_overrides=self.history_store.data.get(
                "interest_rate_overrides", {}
            ),
            inflation_rate=inflation_rate,
            ecb_deposit_rate=ecb_deposit_rate,
            security_name_map=xray_names,
        )
        # Reconstruct truthful Yahoo Finance daily close portfolio history (cached 24h)
        fx_rates = {
            "EUR": 1.0,
            "USD": float(macro_vals.get("ecb_eur_usd") or 1.08),
            "CHF": float(macro_vals.get("ecb_eur_chf") or 0.94),
        }
        yahoo_history, yahoo_names = await async_build_yahoo_portfolio_history(
            self.hass,
            portfolio.get("all_positions", []),
            fx_rates=fx_rates,
            refresh_stale=True,
        )
        merged_name_map = {**yahoo_names, **xray_names}
        if merged_name_map:
            for pos in portfolio.get("all_positions", []):
                p_isin = str(pos.get("isin") or "").strip().upper()
                if p_isin and p_isin in merged_name_map:
                    clean_nm = merged_name_map[p_isin]
                    if pos.get("name") and pos.get("name") != clean_nm:
                        pos.setdefault("raw_name", pos["name"])
                    pos["display_name"] = clean_nm
                    pos["name"] = clean_nm
        yahoo_depot_by_date = {
            str(pt["date"]): float(pt["total_depot"])
            for pt in yahoo_history
            if pt.get("date") and pt.get("total_depot")
        }
        if macro_vals.get("bundesbank_tagesgeld_rate") is not None:
            bbk_tg = round(float(macro_vals["bundesbank_tagesgeld_rate"]), 2)
            portfolio["bundesbank_tagesgeld_rate"] = bbk_tg
            portfolio["tagesgeld_spread_vs_bundesbank"] = round(
                float(portfolio.get("weighted_cash_interest_rate") or 0.0) - bbk_tg, 2
            )

        materialize_recurring_transactions(self.history_store, dry_run=False)
        all_txs = await self.hass.async_add_executor_job(
            deduplicate_transactions,
            self.history_store.get_all_transactions() + mm_transactions,
        )
        exclusions_list: list[dict[str, Any]] = list(
            self.history_store.data.get("exclusions") or []
        )
        excluded_tx_ids = {
            str(e.get("item_id"))
            for e in exclusions_list
            if e.get("item_type") == "tx" and e.get("status") == "excluded"
        }
        excluded_accounts = {
            str(e.get("item_id"))
            for e in exclusions_list
            if e.get("item_type") == "account" and e.get("status") == "excluded"
        }
        auto_budgets = compute_auto_budgets(
            all_txs,
            self.history_store.data.get("budgets", {}),
            own_ibans=own_ibans,
            own_names=own_names,
            custom_rules=self.history_store.data.get("category_rules", []),
            excluded_tx_ids=excluded_tx_ids,
            excluded_accounts=excluded_accounts,
        )
        if auto_budgets and auto_budgets != self.history_store.data.get("budgets", {}):
            self.history_store.data["budgets"] = auto_budgets
        analytics = compute_cashflow_analytics(
            all_txs,
            own_ibans=own_ibans,
            own_names=own_names,
            custom_rules=self.history_store.data.get("category_rules", []),
            budgets=self.history_store.data.get("budgets", {}),
            amortize_annual_in_stats=bool(
                options.get(CONF_AMORTIZE_ANNUAL_IN_STATS, True)
            ),
            excluded_tx_ids=excluded_tx_ids,
            excluded_accounts=excluded_accounts,
            recurring_rules=list(self.history_store.data.get("recurring_rules") or []),
        )
        analytics["multi_year_summary"] = compute_multi_year_summary(
            all_txs, own_ibans, own_names
        )
        analytics["recurring_rules"] = list(
            self.history_store.data.get("recurring_rules") or []
        )

        has_ff = any(
            getattr(c, "connection_type", None) == CONNECTION_TYPE_FINANZFLUSS
            for eid, c in domain_data.items()
            if not str(eid).startswith("_")
        )
        ff_backfill = bool(options.get(CONF_FF_BACKFILL_ENABLED, has_ff))
        merge_backfill_monthly_series(
            analytics,
            self.hass,
            ff_backfill_enabled=ff_backfill,
        )

        can_record_today = cache_mgr.should_record_snapshot(
            self.history_store.data.get("snapshots", {}),
            float(portfolio["total_net_worth"]),
            candidate_cash=float(portfolio.get("total_cash") or 0.0),
            candidate_depot=float(portfolio.get("total_depot") or 0.0),
        )
        if can_record_today:
            self.history_store.record_daily_snapshot(
                {
                    "net_worth": portfolio["total_net_worth"],
                    "total_cash": portfolio["total_cash"],
                    "total_depot": portfolio["total_depot"],
                    "etfs_total": portfolio["etfs_total"],
                    "stocks_total": portfolio["stocks_total"],
                    "crypto_total": portfolio["crypto_total"],
                }
            )
        backfill_historical_snapshots(
            self.hass,
            self.history_store,
            all_txs=all_txs,
            own_ibans=own_ibans,
            own_names=own_names,
            portfolio=portfolio,
            ff_backfill_enabled=ff_backfill,
            yahoo_depot_by_date=yahoo_depot_by_date,
        )
        await self.history_store.async_save()

        hub_entry_id = next(
            (
                e.entry_id
                for e in self.hass.config_entries.async_entries(DOMAIN)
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
        dev_reg = dr.async_get(self.hass)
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

        async def _run_db_sync() -> None:
            try:
                if options.get(CONF_MARIADB_ENABLED, False):
                    await async_sync_mariadb(
                        self.hass,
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
                        manual_accounts=self.history_store.data.get(
                            "manual_accounts", {}
                        ),
                        category_rules=self.history_store.data.get(
                            "category_rules", []
                        ),
                        budgets=self.history_store.data.get("budgets", {}),
                        asset_overrides=self.history_store.data.get(
                            "asset_overrides", {}
                        ),
                        inflation_cache=self.history_store.data.get("inflation_cache"),
                        extra_kv={
                            "provider_lkg_cache": self.history_store.data.get(
                                "provider_lkg_cache"
                            ),
                            "ai_insights": self.history_store.data.get("ai_insights"),
                            "quarantine_queue": self.history_store.data.get(
                                "quarantine_queue"
                            ),
                            "financial_goals": self.history_store.data.get(
                                "financial_goals"
                            ),
                            "recurring_rules": self.history_store.data.get(
                                "recurring_rules"
                            ),
                            "position_tags": self.history_store.data.get(
                                "position_tags"
                            ),
                            "safe_to_spend_config": self.history_store.data.get(
                                "safe_to_spend_config"
                            ),
                        },
                        exclusions=list(
                            self.history_store.data.get("exclusions") or []
                        ),
                        repaired_snapshots=self.history_store.data.get("snapshots", {}),
                        retention_days=retention_days,
                        record_today_snapshot=can_record_today,
                    )
                else:
                    await async_sync_local_db(
                        self.hass,
                        portfolio=portfolio,
                        transactions=all_txs,
                        own_ibans=own_ibans,
                        own_names=own_names,
                        manual_accounts=self.history_store.data.get(
                            "manual_accounts", {}
                        ),
                        category_rules=self.history_store.data.get(
                            "category_rules", []
                        ),
                        budgets=self.history_store.data.get("budgets", {}),
                        asset_overrides=self.history_store.data.get(
                            "asset_overrides", {}
                        ),
                        inflation_cache=self.history_store.data.get("inflation_cache"),
                        retention_days=retention_days,
                    )
            except Exception as err:
                _LOGGER.warning("Background DB sync failed: %s", err)

        self.hass.async_create_background_task(
            _run_db_sync(), name="finance_hub_db_sync"
        )

        snapshots_365d = self.history_store.get_recent_snapshots(365)
        xray_payload = await self.xray_engine.async_compute(
            positions=portfolio.get("all_positions", []),
            snapshots=snapshots_365d,
            ecb_deposit_rate=ecb_deposit_rate,
            force_for_panel=True,
            yahoo_history=yahoo_history,
        )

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
        yield_by_range = {
            r_key: compute_yield_and_tax_summary(all_txs, since_date=cutoff)
            for r_key, cutoff in range_cutoffs.items()
        }
        portfolio["yield_by_range"] = yield_by_range

        plus_payload = compute_plus_analytics(
            portfolio=portfolio,
            analytics=analytics,
            xray=xray_payload,
            transactions=all_txs,
            manual_accounts=self.history_store.data.get("manual_accounts", {}),
            goals=list(self.history_store.data.get("financial_goals") or []),
            snapshots=snapshots_365d,
            safe_to_spend_config=self.history_store.data.get("safe_to_spend_config"),
        )
        await self.xray_engine._ensure_loaded()
        plus_payload["breakdown"] = compute_portfolio_breakdown(
            portfolio.get("all_positions", []),
            self.xray_engine._cache,
        )
        plus_payload["position_tags"] = dict(
            self.history_store.data.get("position_tags") or {}
        )

        payload = {
            "portfolio": portfolio,
            "portfolio_history": yahoo_history,
            "analytics": analytics,
            "xray": xray_payload,
            "plus": plus_payload,
            "safe_to_spend_config": dict(
                self.history_store.data.get("safe_to_spend_config") or {}
            ),
            "manual_accounts": dict(self.history_store.data.get("manual_accounts", {})),
            "snapshots_30d": self.history_store.get_recent_snapshots(30),
            "inflation_source": inflation_source,
            "macro": macro_data,
            "transactions": all_txs,
            "own_ibans": sorted(own_ibans),
            "own_names": sorted(own_names),
            "degraded_providers": cache_mgr.degraded_providers,
            "provider_health": cache_mgr.provider_health,
            "quarantine_queue": dict(
                self.history_store.data.get("quarantine_queue") or {}
            ),
            "exclusions": list(self.history_store.data.get("exclusions") or []),
        }
        self.async_set_updated_data(payload)
        return payload
