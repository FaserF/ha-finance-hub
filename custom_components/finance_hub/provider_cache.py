"""Hub-level Last-Known-Good (LKG) provider cache, dip guard, and snapshot sanitizer."""

from __future__ import annotations

import copy
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from .snapshot_repair import _record_quarantine_item, repair_corrupted_snapshots

_LOGGER = logging.getLogger(__name__)

DEFAULT_LKG_TTL_HOURS = 168  # kept for backwards compatibility
DEFAULT_STALE_AFTER_HOURS = 24

__all__ = [
    "DEFAULT_LKG_TTL_HOURS",
    "DEFAULT_STALE_AFTER_HOURS",
    "ProviderCacheManager",
    "_age_hours",
    "_parse_iso",
    "_record_quarantine_item",
    "repair_corrupted_snapshots",
]


def _age_hours(ts: Any, now: datetime) -> float | None:
    dt = _parse_iso(ts)
    if dt is None:
        return None
    return round(max(0.0, (now - dt).total_seconds() / 3600.0), 2)


def _parse_iso(ts: Any) -> datetime | None:
    if not isinstance(ts, str) or not ts.strip():
        return None
    try:
        dt = datetime.fromisoformat(ts)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


class ProviderCacheManager:
    """Manage LKG provider caches and protect net-worth snapshots from API outage dips."""

    def __init__(
        self,
        store_data: dict[str, Any],
        ttl_hours: int = DEFAULT_LKG_TTL_HOURS,
        stale_after_hours: int = DEFAULT_STALE_AFTER_HOURS,
    ) -> None:
        self._store = store_data
        self._ttl = timedelta(hours=max(1, ttl_hours))
        self._stale_after = timedelta(hours=max(1, stale_after_hours))
        self._cache: dict[str, Any] = self._store.setdefault("provider_lkg_cache", {})
        self.degraded_providers: list[dict[str, str]] = []
        self.provider_health: dict[str, dict[str, Any]] = {}

    def _is_fresh(self, entry: dict[str, Any], now: datetime) -> bool:
        dt = _parse_iso(entry.get("updated_at"))
        return dt is not None and (now - dt) <= self._stale_after

    def _has_lkg_data(self, entry: Any) -> bool:
        return isinstance(entry, dict) and bool(entry.get("updated_at"))

    def _set_health(
        self,
        name: str,
        status: str,
        *,
        last_sync: str = "",
        age_hours: float | None = None,
        reason: str = "",
    ) -> None:
        self.provider_health[name] = {
            "name": name,
            "status": status,
            "stale": status != "online",
            "last_sync": last_sync,
            "age_hours": age_hours,
            "reason": reason,
        }

    def resolve_fints_entry(
        self,
        entry_id: str,
        label: str,
        coord: Any,
    ) -> dict[str, Any] | None:
        """Return live FinTS/bank coordinator data or fall back to LKG cache."""
        now = datetime.now(UTC)
        fints_cache: dict[str, Any] = self._cache.setdefault("fints", {})
        data = getattr(coord, "data", None) if coord is not None else None
        online = (
            bool(getattr(coord, "last_update_success", True))
            if coord is not None
            else False
        )

        has_accounts = isinstance(data, dict) and bool(data.get("accounts"))
        if isinstance(data, dict) and has_accounts and online:
            ts = now.isoformat()
            fints_cache[entry_id] = {
                "updated_at": ts,
                "data": copy.deepcopy(
                    {
                        "bank_name": data.get("bank_name"),
                        "accounts": data.get("accounts"),
                        "holdings_accounts": data.get("holdings_accounts"),
                    }
                ),
            }
            self._set_health(label, "online", last_sync=ts, age_hours=0.0)
            return data

        cached = fints_cache.get(entry_id)
        if self._has_lkg_data(cached):
            cached_data = copy.deepcopy(cached.get("data") or {})
            cached_ts = str(cached.get("updated_at") or "")
            age = _age_hours(cached_ts, now)
            if has_accounts:
                self._set_health(
                    label,
                    "stale",
                    last_sync=cached_ts,
                    age_hours=age,
                    reason="update_failed_using_live_data",
                )
                return data
            reason = (
                "offline_lkg_cache"
                if self._is_fresh(cached, now)
                else "stale_lkg_cache"
            )
            self._set_health(
                label, "offline_lkg", last_sync=cached_ts, age_hours=age, reason=reason
            )
            self.degraded_providers.append(
                {
                    "name": label,
                    "reason": reason,
                    "cached_at": cached_ts,
                }
            )
            return cached_data

        if isinstance(data, dict) and has_accounts:
            self._set_health(
                label,
                "stale",
                last_sync="",
                age_hours=None,
                reason="no_cache_using_partial_data",
            )
            return data

        self._set_health(
            label,
            "unavailable",
            last_sync="",
            age_hours=None,
            reason="unavailable_no_cache",
        )
        self.degraded_providers.append(
            {
                "name": label,
                "reason": "unavailable_no_cache",
                "cached_at": "",
            }
        )
        return None

    def resolve_external_brokers(self, external_data: dict[str, Any]) -> dict[str, Any]:
        """Protect external broker aggregation against transient empty/offline responses."""
        now = datetime.now(UTC)
        ext_cache: dict[str, Any] = self._cache.setdefault("external", {})
        excluded_brokers: set[str] = set(external_data.get("excluded_brokers") or ())
        for ex_key in excluded_brokers:
            ext_cache.pop(ex_key, None)
        brokers: dict[str, Any] = dict(external_data.get("brokers") or {})
        accounts: list[dict[str, Any]] = list(external_data.get("accounts") or [])
        positions: list[dict[str, Any]] = list(external_data.get("positions") or [])

        # Group live accounts & positions by normalized broker key (provider first!)
        def _broker_key(item: dict[str, Any]) -> str:
            prov = str(item.get("provider") or "").lower()
            if "finanzfluss" in prov:
                return "finanzfluss"
            if "traderepublic" in prov or "trade_republic" in prov:
                return "trade_republic"
            if "trading212" in prov or "trading_212" in prov:
                return "trading_212"
            if "alpaca" in prov:
                return "alpaca"
            low = str(item.get("broker") or "").lower()
            if "trade republic" in low:
                return "trade_republic"
            if "trading 212" in low or "trading212" in low:
                return "trading_212"
            if "alpaca" in low:
                return "alpaca"
            return "finanzfluss"

        for b_key, b_info in list(brokers.items()):
            b_cash = float(b_info.get("cash") or 0.0)
            b_depot = float(b_info.get("depot_value") or 0.0)
            b_pos_cnt = int(b_info.get("positions_count") or 0)
            b_stale = bool(b_info.get("stale", False))
            b_avail = b_info.get("available", True)
            has_value = (b_cash > 0 or b_depot > 0 or b_pos_cnt > 0) and b_avail

            if has_value and not b_stale:
                b_accs = [a for a in accounts if _broker_key(a) == b_key]
                b_pos = [p for p in positions if _broker_key(p) == b_key]
                ext_cache[b_key] = {
                    "updated_at": now.isoformat(),
                    "info": copy.deepcopy(b_info),
                    "accounts": copy.deepcopy(b_accs),
                    "positions": copy.deepcopy(b_pos),
                }
            elif not has_value:
                cached = ext_cache.get(b_key)
                if self._has_lkg_data(cached):
                    c_info = copy.deepcopy(cached.get("info") or {})
                    cached_ts = str(cached.get("updated_at") or "")
                    c_info["stale"] = True
                    c_info["last_sync"] = cached_ts
                    c_info["age_hours"] = _age_hours(cached_ts, now)
                    brokers[b_key] = c_info
                    accounts = [a for a in accounts if _broker_key(a) != b_key]
                    positions = [p for p in positions if _broker_key(p) != b_key]
                    accounts.extend(copy.deepcopy(cached.get("accounts") or []))
                    positions.extend(copy.deepcopy(cached.get("positions") or []))
                    reason = (
                        "offline_lkg_cache"
                        if self._is_fresh(cached, now)
                        else "stale_lkg_cache"
                    )
                    self._set_health(
                        b_key.replace("_", " ").title(),
                        "offline_lkg",
                        last_sync=cached_ts,
                        age_hours=c_info["age_hours"],
                        reason=reason,
                    )
                    self.degraded_providers.append(
                        {
                            "name": b_key.replace("_", " ").title(),
                            "reason": reason,
                            "cached_at": cached_ts,
                        }
                    )
                else:
                    self._set_health(
                        b_key.replace("_", " ").title(),
                        "unavailable",
                        reason="unavailable_no_cache",
                    )
                    self.degraded_providers.append(
                        {
                            "name": b_key.replace("_", " ").title(),
                            "reason": "unavailable_no_cache",
                            "cached_at": "",
                        }
                    )
            elif b_stale:
                self.degraded_providers.append(
                    {
                        "name": b_key.replace("_", " ").title(),
                        "reason": "stale_provider_cache",
                        "cached_at": now.isoformat(),
                    }
                )

        # Also restore any previously cached broker that completely vanished (e.g. startup race or prolonged outage)
        for b_key, cached in ext_cache.items():
            if b_key in brokers or not self._has_lkg_data(cached):
                continue
            c_info = copy.deepcopy(cached.get("info") or {})
            cached_ts = str(cached.get("updated_at") or "")
            c_info["stale"] = True
            c_info["last_sync"] = cached_ts
            c_info["age_hours"] = _age_hours(cached_ts, now)
            brokers[b_key] = c_info
            accounts.extend(copy.deepcopy(cached.get("accounts") or []))
            positions.extend(copy.deepcopy(cached.get("positions") or []))
            reason = (
                "startup_lkg_cache"
                if self._is_fresh(cached, now)
                else "stale_lkg_cache"
            )
            self._set_health(
                b_key.replace("_", " ").title(),
                "offline_lkg",
                last_sync=cached_ts,
                age_hours=c_info["age_hours"],
                reason=reason,
            )
            self.degraded_providers.append(
                {
                    "name": b_key.replace("_", " ").title(),
                    "reason": reason,
                    "cached_at": cached_ts,
                }
            )

        total_cash = sum(float(b.get("cash") or 0.0) for b in brokers.values())
        total_depot = sum(float(b.get("depot_value") or 0.0) for b in brokers.values())
        return {
            **external_data,
            "brokers": brokers,
            "accounts": accounts,
            "positions": positions,
            "total_cash": round(total_cash, 2),
            "total_depot": round(total_depot, 2),
        }

    def should_record_snapshot(
        self,
        snapshots: dict[str, dict[str, Any]],
        candidate_nw: float,
        *,
        candidate_cash: float | None = None,
        candidate_depot: float | None = None,
    ) -> bool:
        """Return False if recording candidate_nw today would introduce an outage dip or error spike."""
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        has_unrecovered = any(
            d.get("reason") == "unavailable_no_cache" for d in self.degraded_providers
        )
        if has_unrecovered:
            return False

        existing_today = snapshots.get(today)
        if isinstance(existing_today, dict):
            existing_nw = float(existing_today.get("net_worth") or 0.0)
            existing_depot = float(existing_today.get("total_depot") or 0.0)
            # Never overwrite a healthy today snapshot with a >50% drop or missing depot
            if existing_nw > 1000 and candidate_nw < existing_nw * 0.50:
                return False
            if (
                existing_nw > 1000
                and candidate_nw < existing_nw * 0.75
                and self.degraded_providers
            ):
                return False
            if (
                candidate_depot is not None
                and existing_depot > 1000
                and candidate_depot < existing_depot * 0.35
            ):
                return False

        # Compare against the most recent healthy snapshot before today
        prev_keys = [k for k in sorted(snapshots.keys()) if k < today]
        for k in reversed(prev_keys[-14:]):
            prev_s = snapshots[k]
            prev_nw = float(prev_s.get("net_worth") or 0.0)
            prev_depot = float(prev_s.get("total_depot") or 0.0)
            if prev_nw > 1000:
                if candidate_nw <= 0:
                    return False
                # Boot-race guard: reject >50% drop or missing depot even before degraded_providers populates
                if candidate_nw < prev_nw * 0.50:
                    return False
                if candidate_nw < prev_nw * 0.65 and self.degraded_providers:
                    return False
                if (
                    candidate_depot is not None
                    and prev_depot > 1000
                    and candidate_depot < prev_depot * 0.35
                ):
                    return False
                if (
                    candidate_depot is not None
                    and prev_depot > 1000
                    and self.degraded_providers
                    and candidate_depot < prev_depot * 0.80
                ):
                    _LOGGER.warning(
                        "Skipping daily snapshot: partial depot %.2f vs %.2f (>20%% drop) with degraded providers %s",
                        candidate_depot,
                        prev_depot,
                        [d.get("name") for d in self.degraded_providers],
                    )
                    return False
                if candidate_cash is not None:
                    prev_cash = float(prev_s.get("total_cash") or 0.0)
                    if (
                        prev_cash > 0
                        and candidate_cash > prev_cash + 40000
                        and candidate_cash > prev_cash * 3
                        and candidate_nw > prev_nw * 1.12
                    ):
                        return False
                break
        return True
