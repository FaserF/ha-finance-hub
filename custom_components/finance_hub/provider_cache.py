"""Hub-level Last-Known-Good (LKG) provider cache, dip guard, and snapshot sanitizer."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from typing import Any

DEFAULT_LKG_TTL_HOURS = 168  # kept for backwards compatibility
DEFAULT_STALE_AFTER_HOURS = 24


def _age_hours(ts: Any, now: datetime) -> float | None:
    dt = _parse_iso(ts)
    if dt is None:
        return None
    return round(max(0.0, (now - dt).total_seconds() / 3600.0), 2)


def _record_quarantine_item(
    store: dict[str, Any],
    *,
    item_id: str,
    item_type: str,
    reason: str,
    original: dict[str, Any],
    repaired: dict[str, Any],
) -> None:
    queue: dict[str, dict[str, Any]] = store.setdefault("quarantine_queue", {})
    existing = queue.get(item_id)
    if isinstance(existing, dict) and existing.get("status") in (
        "approved",
        "restored",
        "excluded",
    ):
        return
    queue[item_id] = {
        "id": item_id,
        "item_type": item_type,
        "reason": reason,
        "status": "quarantined",
        "original": copy.deepcopy(original),
        "repaired": copy.deepcopy(repaired),
        "updated_at": datetime.now(UTC).isoformat(),
    }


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
                if self._has_lkg_data(cached):
                    c_info = copy.deepcopy(cached.get("info") or {})
                    cached_ts = str(cached.get("updated_at") or "")
                    c_info["stale"] = True
                    c_info["last_sync"] = cached_ts
                    c_info["age_hours"] = _age_hours(cached_ts, now)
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


def repair_corrupted_snapshots(
    snapshots: dict[str, dict[str, Any]],
    *,
    store_data: dict[str, Any] | None = None,
) -> int:
    """Repair isolated API-outage dips and paper-trading/error spikes via linear interpolation."""
    if len(snapshots) < 3:
        return 0
    quarantine_q = (
        (store_data or {}).get("quarantine_queue")
        if isinstance(store_data, dict)
        else {}
    )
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

    def _is_outlier(
        prev_s: dict[str, Any], cur_s: dict[str, Any], prev_nw: float
    ) -> bool:
        if prev_nw <= 1000:
            return False
        cur_nw = float(cur_s.get("net_worth") or 0.0)
        if cur_nw < prev_nw * 0.65:
            return True
        if cur_nw > prev_nw * 1.15:
            return True
        prev_cash = float(prev_s.get("total_cash") or 0.0)
        cur_cash = float(cur_s.get("total_cash") or 0.0)
        if prev_cash > 0 and cur_cash > prev_cash + 40000 and cur_cash > prev_cash * 3:
            return True
        return False

    # Find maximal runs of 1..21 consecutive outlier days (dips or spikes) bounded by healthy days
    i = 1
    while i < len(keys) - 1:
        prev_s = snapshots[keys[i - 1]]
        prev_nw = float(prev_s.get("net_worth") or 0.0)
        cur_s = snapshots[keys[i]]
        if _is_outlier(prev_s, cur_s, prev_nw):
            # Look ahead up to 21 days for return to baseline band
            rebound_idx: int | None = None
            for j in range(i + 1, min(len(keys), i + 22)):
                cand_s = snapshots[keys[j]]
                cand_nw = float(cand_s.get("net_worth") or 0.0)
                if prev_nw * 0.80 <= cand_nw <= prev_nw * 1.15:
                    rebound_idx = j
                    break
            if rebound_idx is not None:
                next_s = snapshots[keys[rebound_idx]]
                span = rebound_idx - (i - 1)
                for step in range(1, span):
                    target_key = keys[i - 1 + step]
                    q_id = f"snapshot:{target_key}"
                    if (
                        isinstance(quarantine_q, dict)
                        and isinstance(quarantine_q.get(q_id), dict)
                        and quarantine_q[q_id].get("status") == "restored"
                    ):
                        continue
                    orig = dict(snapshots[target_key])
                    frac = step / span
                    updated = dict(orig)
                    for fld in fields:
                        v0 = float(prev_s.get(fld) or 0.0)
                        v1 = float(next_s.get(fld) or 0.0)
                        updated[fld] = round(v0 + (v1 - v0) * frac, 2)
                    reason = (
                        "spike"
                        if float(orig.get("net_worth") or 0.0) > prev_nw
                        else "dip"
                    )
                    updated["interpolated"] = True
                    updated["outlier_reason"] = reason
                    snapshots[target_key] = updated
                    if isinstance(store_data, dict):
                        _record_quarantine_item(
                            store_data,
                            item_id=q_id,
                            item_type="snapshot",
                            reason=reason,
                            original=orig,
                            repaired=updated,
                        )
                    repaired += 1
                i = rebound_idx + 1
                continue
        i += 1

    # Also repair a corrupted trailing snapshot (e.g. boot-race 10 EUR with 0 depot after healthy baseline)
    if len(keys) >= 2:
        last_key = keys[-1]
        last_s = snapshots[last_key]
        prev_healthy: dict[str, Any] | None = None
        for k in reversed(keys[:-1][-14:]):
            cand = snapshots[k]
            if float(cand.get("net_worth") or 0.0) > 1000:
                prev_healthy = cand
                break
        if prev_healthy is not None:
            p_nw = float(prev_healthy.get("net_worth") or 0.0)
            p_dep = float(prev_healthy.get("total_depot") or 0.0)
            l_nw = float(last_s.get("net_worth") or 0.0)
            l_dep = float(last_s.get("total_depot") or 0.0)
            if l_nw < p_nw * 0.50 and (p_dep > 1000 and l_dep < p_dep * 0.35):
                q_id = f"snapshot:{last_key}"
                if not (
                    isinstance(quarantine_q, dict)
                    and isinstance(quarantine_q.get(q_id), dict)
                    and quarantine_q[q_id].get("status") == "restored"
                ):
                    orig = dict(last_s)
                    updated = dict(prev_healthy)
                    updated["date"] = last_key
                    updated["interpolated"] = True
                    updated["outlier_reason"] = "trailing_boot_dip"
                    snapshots[last_key] = updated
                    if isinstance(store_data, dict):
                        _record_quarantine_item(
                            store_data,
                            item_id=q_id,
                            item_type="snapshot",
                            reason="trailing_boot_dip",
                            original=orig,
                            repaired=updated,
                        )
                    repaired += 1
    return repaired
