"""Central Wealth & Portfolio Hub coordinator aggregating all FinTS & external brokers."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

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
    CONF_MARIADB_ENABLED,
    CONF_RETENTION_DAYS,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_FINTS,
    CONNECTION_TYPE_HUB,
    DEFAULT_INCLUDE_PAPER_TRADING,
    DEFAULT_INFLATION_MODE,
    DEFAULT_INFLATION_RATE,
    DEFAULT_MACRO_SCAN_INTERVAL_DAYS,
    DEFAULT_RETENTION_DAYS,
    DOMAIN,
)
from .db_helpers import async_hydrate_hub_store
from .dedup import deduplicate_transactions
from .discovery import discover_external_brokers
from .history_backfill import (
    async_build_yahoo_portfolio_history,
    backfill_historical_snapshots,
    merge_backfill_monthly_series,
)
from .history_store import FinTSHistoryStore
from .history_yahoo import build_yahoo_by_date
from .hub_coordinator_helpers import (
    ECB_DE_HICP_URL,
    ECB_DEPOSIT_RATE_URL,
    INFLATION_CACHE_TTL,
    apply_display_name_map,
    apply_fx_to_foreign_positions,
    async_fetch_ecb_rate,
    async_run_hub_db_sync,
    collect_fints_and_mm_data,
    compute_portfolio_daily_pnl,
    compute_yield_by_range,
    enrich_empty_psd2_transactions,
    update_hub_device_metadata,
)
from .hub_hygiene import compute_hub_analytics_and_hygiene, dispatch_cancellation_events
from .macro_client import MacroDataClient
from .mail_hub_source import async_fetch_mail_hub_documents
from .moneymanager_sync import (
    compute_multi_year_summary,
    materialize_recurring_transactions,
)
from .plus_features import compute_plus_analytics, compute_portfolio_breakdown
from .portfolio import compute_portfolio_analytics
from .provider_cache import ProviderCacheManager, repair_corrupted_snapshots
from .providers import CONNECTION_TYPE_FINANZFLUSS
from .snapshot_repair import migrate_corrupted_snapshots
from .xray import FinTSXRayEngine

_LOGGER = logging.getLogger(__name__)

HUB_COORDINATOR_KEY = "_hub_coordinator"
HUB_ENTITIES_ADDED_KEY = "_hub_entities_added"
CONF_INCLUDED_FINTS_ENTRIES = "included_fints_entries"

__all__ = [
    "CONF_INCLUDED_FINTS_ENTRIES", "ECB_DEPOSIT_RATE_URL", "ECB_DE_HICP_URL",
    "HUB_COORDINATOR_KEY", "HUB_ENTITIES_ADDED_KEY", "INFLATION_CACHE_TTL",
    "FinTSPortfolioHubCoordinator", "async_fetch_ecb_rate",
]


class FinTSPortfolioHubCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Central coordinator aggregating all FinTS banks, external brokers, and manual accounts."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the central portfolio hub coordinator."""
        super().__init__(hass, _LOGGER, name=f"{DOMAIN}_portfolio_hub")
        self.history_store = FinTSHistoryStore(hass, "portfolio_hub")
        self.xray_engine = FinTSXRayEngine(hass)
        self.macro_client = MacroDataClient(hass)
        self._mariadb_hydrated = False
        self._last_mariadb_on: bool | None = None
        self._recompute_lock = asyncio.Lock()
        self._recompute_pending = False
        self._db_sync_task: asyncio.Task[Any] | None = None
        self._db_sync_dirty = False

    def _maybe_reschedule_db_sync(self) -> None:
        if self._db_sync_dirty and not getattr(self.hass, "is_stopping", False):
            self._db_sync_dirty = False
            self._recompute_pending = True

    def cancel_background_tasks(self) -> None:
        """Cancel pending background DB sync tasks during shutdown."""
        task = self._db_sync_task
        self._db_sync_task = None
        if task is not None and not task.done():
            task.cancel()

    def _get_bank_coordinators(self) -> list[tuple[str, Any]]:
        """Return only FinTS / Enable Banking (PSD2) bank coordinators."""
        domain_data = self.hass.data.get(DOMAIN, {})
        bank_types = {CONNECTION_TYPE_FINTS, CONNECTION_TYPE_ENABLE_BANKING}
        return [(eid, c) for eid, c in domain_data.items() if not eid.startswith("_") and getattr(c, "connection_type", None) in bank_types]

    def _get_hub_options(self) -> dict[str, Any]:
        """Read hub aggregation options from the Hub config entry (with fallback)."""
        entries = self.hass.config_entries.async_entries(DOMAIN)
        for entry in entries:
            if entry.disabled_by is None and entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_HUB:
                return dict(entry.options or {})
        for _, coord in self._get_bank_coordinators():
            if hasattr(coord, "entry") and coord.entry.options:
                return dict(coord.entry.options)
        for entry in entries:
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
        if getattr(self.hass, "is_stopping", False):
            return self.data or {}
        if self._recompute_lock.locked():
            self._recompute_pending = True
            async with self._recompute_lock:
                return self.data or {}
        async with self._recompute_lock:
            try:
                while True:
                    if getattr(self.hass, "is_stopping", False):
                        return self.data or {}
                    self._recompute_pending = False
                    result = await self._async_recompute_once()
                    if not self._recompute_pending:
                        return result
            finally:
                self._recompute_pending = False

    async def _async_recompute_once(self) -> dict[str, Any]:
        await self.history_store.async_load()
        options = self._get_hub_options()
        mariadb_on = bool(options.get(CONF_MARIADB_ENABLED, False))
        retention_days = int(
            options.get(CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS) or 0
        )
        self.history_store.unlimited = True
        self.history_store.retention_days = retention_days
        if self._last_mariadb_on is False and mariadb_on:
            self._mariadb_hydrated = False
        self._last_mariadb_on = mariadb_on
        if not self._mariadb_hydrated:
            self._mariadb_hydrated = await async_hydrate_hub_store(
                self.hass, options, self.history_store.data
            )

        store_data = self.history_store.data
        cache_mgr = ProviderCacheManager(store_data)
        bank_coords = self._get_bank_coordinators()
        included_ids = set(options.get(CONF_INCLUDED_FINTS_ENTRIES) or [])
        excluded_ids: set[str] = set(options.get("excluded_fints_entries") or [])
        if included_ids:
            excluded_ids |= {eid for eid, _ in bank_coords if eid not in included_ids}
        include_paper = bool(
            options.get(CONF_INCLUDE_PAPER_TRADING, DEFAULT_INCLUDE_PAPER_TRADING)
        )
        domain_data = self.hass.data.get(DOMAIN, {})
        (
            merged_accounts,
            merged_holdings,
            own_ibans,
            own_names,
            mm_transactions,
        ) = collect_fints_and_mm_data(
            domain_data,
            bank_coords,
            excluded_ids,
            include_paper,
            cache_mgr,
            self.history_store,
        )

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
            manual_accounts=store_data.get("manual_accounts", {}),
            asset_overrides=store_data.get("asset_overrides", {}),
            interest_rate_overrides=store_data.get("interest_rate_overrides", {}),
            inflation_rate=inflation_rate,
            ecb_deposit_rate=ecb_deposit_rate,
            security_name_map=xray_names,
        )
        fx_rates = {
            "EUR": 1.0,
            "USD": float(macro_vals.get("ecb_eur_usd") or 1.08),
            "CHF": float(macro_vals.get("ecb_eur_chf") or 0.94),
        }
        apply_fx_to_foreign_positions(portfolio, fx_rates)
        yahoo_history, yahoo_names = await async_build_yahoo_portfolio_history(
            self.hass,
            portfolio.get("all_positions", []),
            fx_rates=fx_rates,
            refresh_stale=True,
        )
        apply_display_name_map(portfolio, {**yahoo_names, **xray_names})
        compute_portfolio_daily_pnl(portfolio)
        yahoo_by_date = build_yahoo_by_date(yahoo_history)
        yahoo_depot_by_date = {k: v["total_depot"] for k, v in yahoo_by_date.items()}
        migrate_corrupted_snapshots(store_data, yahoo_by_date=yahoo_by_date)
        repair_corrupted_snapshots(
            store_data.setdefault("snapshots", {}),
            store_data=store_data,
            yahoo_by_date=yahoo_by_date,
        )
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
        enrich_empty_psd2_transactions(all_txs, domain_data)
        exclusions_list: list[dict[str, Any]] = list(store_data.get("exclusions") or [])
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
        hygiene = compute_hub_analytics_and_hygiene(
            all_txs=all_txs,
            portfolio=portfolio,
            store_data=self.history_store.data,
            own_ibans=own_ibans,
            own_names=own_names,
            amortize_annual_in_stats=bool(options.get(CONF_AMORTIZE_ANNUAL_IN_STATS, True)),
            excluded_tx_ids=excluded_tx_ids,
            excluded_accounts=excluded_accounts,
        )
        analytics = hygiene["analytics"]
        analytics["multi_year_summary"] = compute_multi_year_summary(
            all_txs, own_ibans, own_names
        )
        analytics["recurring_rules"] = list(store_data.get("recurring_rules") or [])

        has_ff = any(
            getattr(c, "connection_type", None) == CONNECTION_TYPE_FINANZFLUSS
            for eid, c in domain_data.items()
            if not str(eid).startswith("_")
        )
        ff_backfill = bool(options.get(CONF_FF_BACKFILL_ENABLED, has_ff))
        merge_backfill_monthly_series(
            analytics, self.hass, ff_backfill_enabled=ff_backfill
        )

        can_record_today = cache_mgr.should_record_snapshot(
            self.history_store.data.get("snapshots", {}),
            float(portfolio["total_net_worth"]),
            candidate_cash=float(portfolio.get("total_cash") or 0.0),
            candidate_depot=float(portfolio.get("total_depot") or 0.0),
        )
        if can_record_today:
            self.history_store.record_daily_snapshot({
                "net_worth": portfolio["total_net_worth"],
                "total_cash": portfolio["total_cash"],
                "total_depot": portfolio["total_depot"],
                "etfs_total": portfolio["etfs_total"],
                "stocks_total": portfolio["stocks_total"],
                "crypto_total": portfolio["crypto_total"],
                "etc_total": portfolio["etc_total"],
                "source": "live", "backfilled": False, "interpolated": False,
            })
        backfill_historical_snapshots(
            self.hass, self.history_store, all_txs=all_txs, own_ibans=own_ibans,
            own_names=own_names, portfolio=portfolio, ff_backfill_enabled=ff_backfill,
            yahoo_depot_by_date=yahoo_depot_by_date, yahoo_by_date=yahoo_by_date,
            skip_today=not can_record_today,
        )
        await self.history_store.async_save()
        update_hub_device_metadata(self.hass)

        if not getattr(self.hass, "is_stopping", False):
            if self._db_sync_task is None or self._db_sync_task.done():
                self._db_sync_dirty = False
                self._db_sync_task = self.hass.async_create_background_task(
                    async_run_hub_db_sync(self.hass, options, self.history_store, portfolio, all_txs, own_ibans, own_names, retention_days, can_record_today),
                    name="finance_hub_db_sync",
                )
                self._db_sync_task.add_done_callback(lambda _: self._maybe_reschedule_db_sync())
            else:
                self._db_sync_dirty = True

        snapshots_365d = self.history_store.get_recent_snapshots(365)
        xray_payload = await self.xray_engine.async_compute(
            positions=portfolio.get("all_positions", []),
            snapshots=snapshots_365d,
            ecb_deposit_rate=ecb_deposit_rate,
            force_for_panel=True,
            yahoo_history=yahoo_history,
        )
        portfolio["yield_by_range"] = compute_yield_by_range(all_txs)

        plus_payload = compute_plus_analytics(
            portfolio=portfolio,
            analytics=analytics,
            xray=xray_payload,
            transactions=hygiene["enriched_txs"],
            manual_accounts=self.history_store.data.get("manual_accounts", {}),
            goals=list(self.history_store.data.get("financial_goals") or []),
            snapshots=snapshots_365d,
            safe_to_spend_config=self.history_store.data.get("safe_to_spend_config"),
            reimbursements=hygiene["reimbursements"],
            excluded_tx_ids=excluded_tx_ids,
        )
        plus_payload["breakdown"] = compute_portfolio_breakdown(
            portfolio.get("all_positions", []),
            self.xray_engine._cache,
        )
        plus_payload["position_tags"] = dict(store_data.get("position_tags") or {})

        mail_hub_documents = await async_fetch_mail_hub_documents(self.hass)
        payload = {
            "portfolio": portfolio,
            "portfolio_history": yahoo_history,
            "analytics": analytics,
            "xray": xray_payload,
            "plus": plus_payload,
            "safe_to_spend_config": dict(store_data.get("safe_to_spend_config") or {}),
            "manual_accounts": dict(store_data.get("manual_accounts", {})),
            "snapshots_30d": self.history_store.get_recent_snapshots(30),
            "inflation_source": inflation_source,
            "macro": macro_data,
            "transactions": all_txs,
            "mail_hub_documents": mail_hub_documents,
            "own_ibans": sorted(own_ibans),
            "own_names": sorted(own_names),
            "degraded_providers": cache_mgr.degraded_providers,
            "provider_health": cache_mgr.provider_health,
            "quarantine_queue": dict(store_data.get("quarantine_queue") or {}),
            "exclusions": list(store_data.get("exclusions") or []),
            "contracts_lifecycle": hygiene["contracts_lifecycle"],
            "contract_merge_candidates": hygiene["contract_merge_candidates"],
            "insurances_summary": hygiene["insurances_summary"],
            "unclear_queue": hygiene["unclear_queue"],
            "life_areas": hygiene["life_areas"], "tax_summary": hygiene["tax_summary"],
            "hidden_accounts": hygiene["hidden_accounts"], "reimbursements": hygiene["reimbursements"],
            "paired_transfer_ids": hygiene["paired_transfer_ids"],
        }
        if not hasattr(self, "_sent_cancel_alerts"):
            raw_alerts = store_data.get("sent_cancel_alerts") or []
            self._sent_cancel_alerts: set[tuple[str, str]] = {
                (str(a[0]), str(a[1])) for a in raw_alerts if isinstance(a, (list, tuple)) and len(a) == 2
            }
        prev_len = len(self._sent_cancel_alerts)
        dispatch_cancellation_events(self.hass, hygiene["contracts_lifecycle"], self._sent_cancel_alerts)
        if len(self._sent_cancel_alerts) != prev_len:
            store_data["sent_cancel_alerts"] = sorted([a, b] for a, b in self._sent_cancel_alerts)
            await self.history_store.async_save()
        self.async_set_updated_data(payload)
        return payload
