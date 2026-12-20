"""Hub-level Last-Known-Good (LKG) provider cache, dip guard, and snapshot sanitizer."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from typing import Any

DEFAULT_LKG_TTL_HOURS = 168  # 7 days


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
        self, store_data: dict[str, Any], ttl_hours: int = DEFAULT_LKG_TTL_HOURS
    ) -> None:
        self._store = store_data
        self._ttl = timedelta(hours=max(1, ttl_hours))
        self._cache: dict[str, Any] = self._store.setdefault("provider_lkg_cache", {})
        self.degraded_providers: list[dict[str, str]] = []

    def _is_fresh(self, entry: dict[str, Any], now: datetime) -> bool:
        dt = _parse_iso(entry.get("updated_at"))
        return dt is not None and (now - dt) <= self._ttl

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
            fints_cache[entry_id] = {
                "updated_at": now.isoformat(),
                "data": copy.deepcopy(
                    {
                        "bank_name": data.get("bank_name"),
                        "accounts": data.get("accounts"),
                        "holdings_accounts": data.get("holdings_accounts"),
                    }
                ),
            }
            return data

        cached = fints_cache.get(entry_id)
        if isinstance(cached, dict) and self._is_fresh(cached, now):
            cached_data = copy.deepcopy(cached.get("data") or {})
            if has_accounts:
                # Coordinator returned data even though last_update_success was False
                return data
            self.degraded_providers.append(
                {
                    "name": label,
                    "reason": "offline_lkg_cache",
                    "cached_at": str(cached.get("updated_at") or ""),
                }
            )
            return cached_data

        if isinstance(data, dict) and has_accounts:
            return data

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

        # Group live accounts & positions by normalized broker key
        def _broker_key(name: str) -> str:
            low = name.lower()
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
                b_accs = [
                    a
                    for a in accounts
                    if _broker_key(str(a.get("broker") or "")) == b_key
                ]
                b_pos = [
                    p
                    for p in positions
                    if _broker_key(str(p.get("broker") or "")) == b_key
                ]
                ext_cache[b_key] = {
                    "updated_at": now.isoformat(),
                    "info": copy.deepcopy(b_info),
                    "accounts": copy.deepcopy(b_accs),
                    "positions": copy.deepcopy(b_pos),
                }
            elif not has_value:
                cached = ext_cache.get(b_key)
                if isinstance(cached, dict) and self._is_fresh(cached, now):
                    c_info = copy.deepcopy(cached.get("info") or {})
                    c_info["stale"] = True
                    brokers[b_key] = c_info
                    accounts = [
                        a
                        for a in accounts
                        if _broker_key(str(a.get("broker") or "")) != b_key
                    ]
                    positions = [
                        p
                        for p in positions
                        if _broker_key(str(p.get("broker") or "")) != b_key
                    ]
                    accounts.extend(copy.deepcopy(cached.get("accounts") or []))
                    positions.extend(copy.deepcopy(cached.get("positions") or []))
                    self.degraded_providers.append(
                        {
                            "name": b_key.replace("_", " ").title(),
                            "reason": "offline_lkg_cache",
                            "cached_at": str(cached.get("updated_at") or ""),
                        }
                    )
                else:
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

        # Also restore any previously cached broker that completely vanished (e.g. startup race)
        for b_key, cached in ext_cache.items():
            if (
                b_key in brokers
                or not isinstance(cached, dict)
                or not self._is_fresh(cached, now)
            ):
                continue
            c_info = copy.deepcopy(cached.get("info") or {})
            c_info["stale"] = True
            brokers[b_key] = c_info
            accounts.extend(copy.deepcopy(cached.get("accounts") or []))
            positions.extend(copy.deepcopy(cached.get("positions") or []))
            self.degraded_providers.append(
                {
                    "name": b_key.replace("_", " ").title(),
                    "reason": "startup_lkg_cache",
                    "cached_at": str(cached.get("updated_at") or ""),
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
    ) -> bool:
        """Return False if recording candidate_nw today would introduce an outage dip."""
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        has_unrecovered = any(
            d.get("reason") == "unavailable_no_cache" for d in self.degraded_providers
        )
        if has_unrecovered:
            return False

        existing_today = snapshots.get(today)
        if isinstance(existing_today, dict):
            existing_nw = float(existing_today.get("net_worth") or 0.0)
            # Never overwrite a healthy today snapshot with a >25% drop when any provider is degraded
            if (
                existing_nw > 1000
                and candidate_nw < existing_nw * 0.75
                and self.degraded_providers
            ):
                return False

        # Compare against the most recent healthy snapshot before today
        prev_keys = [k for k in sorted(snapshots.keys()) if k < today]
        for k in reversed(prev_keys[-14:]):
            prev_nw = float(snapshots[k].get("net_worth") or 0.0)
            if prev_nw > 1000:
                if candidate_nw <= 0:
                    return False
                if candidate_nw < prev_nw * 0.65 and self.degraded_providers:
                    return False
                break
        return True


def repair_corrupted_snapshots(snapshots: dict[str, dict[str, Any]]) -> int:
    """Repair isolated API-outage dips (e.g. >35% drop that rebounds) via linear interpolation."""
    if len(snapshots) < 3:
        return 0
    keys = sorted(snapshots.keys())
    repaired = 0
    fields = (
        "net_worth",
        "total_cash",
        "total_depot",
        "etfs_total",
        "stocks_total",
        "crypto_total",
    )

    # Find maximal runs of 1..3 consecutive dipped days bounded by healthy days
    i = 1
    while i < len(keys) - 1:
        prev_s = snapshots[keys[i - 1]]
        prev_nw = float(prev_s.get("net_worth") or 0.0)
        cur_nw = float(snapshots[keys[i]].get("net_worth") or 0.0)
        if prev_nw > 1000 and cur_nw < prev_nw * 0.65:
            # Look ahead up to 3 days for rebound
            rebound_idx: int | None = None
            for j in range(i + 1, min(len(keys), i + 4)):
                cand_nw = float(snapshots[keys[j]].get("net_worth") or 0.0)
                if cand_nw >= prev_nw * 0.80:
                    rebound_idx = j
                    break
            if rebound_idx is not None:
                next_s = snapshots[keys[rebound_idx]]
                span = rebound_idx - (i - 1)
                for step in range(1, span):
                    target_key = keys[i - 1 + step]
                    frac = step / span
                    updated = dict(snapshots[target_key])
                    for fld in fields:
                        v0 = float(prev_s.get(fld) or 0.0)
                        v1 = float(next_s.get(fld) or 0.0)
                        updated[fld] = round(v0 + (v1 - v0) * frac, 2)
                    updated["interpolated"] = True
                    snapshots[target_key] = updated
                    repaired += 1
                i = rebound_idx + 1
                continue
        i += 1
    return repaired
