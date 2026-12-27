"""Quarantine recording and snapshot outlier repair helpers."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any

MAX_LINEAR_INTERP_GAP_DAYS = 2
SNAPSHOT_MIGRATION_VERSION = 2

_ASSET_CLASS_FIELDS = (
    "etfs_total",
    "stocks_total",
    "crypto_total",
    "etc_total",
)
_CORE_FIELDS = (
    "net_worth",
    "total_cash",
    "total_depot",
    *_ASSET_CLASS_FIELDS,
)


def _lookup_yahoo_for_date(
    yahoo_by_date: dict[str, dict[str, float]] | None,
    ds: str,
) -> dict[str, float] | None:
    if not yahoo_by_date:
        return None
    if ds in yahoo_by_date:
        return yahoo_by_date[ds]
    prev_key = None
    for yk in sorted(yahoo_by_date.keys()):
        if yk <= ds:
            prev_key = yk
        else:
            break
    return yahoo_by_date.get(prev_key) if prev_key is not None else None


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


def _apply_reconstructed_day(
    target: dict[str, Any],
    target_key: str,
    *,
    prev_s: dict[str, Any],
    y_data: dict[str, float] | None,
    reason: str,
) -> dict[str, Any]:
    updated = dict(target)
    if y_data and float(y_data.get("total_depot") or 0.0) > 0:
        prev_cash = float(prev_s.get("total_cash") or 0.0)
        dep_val = round(float(y_data["total_depot"]), 2)
        updated["date"] = target_key
        updated["total_cash"] = round(prev_cash, 2)
        updated["total_depot"] = dep_val
        updated["net_worth"] = round(prev_cash + dep_val, 2)
        for cls_f in _ASSET_CLASS_FIELDS:
            updated[cls_f] = (
                round(float(y_data[cls_f]), 2) if y_data.get(cls_f) is not None else None
            )
        updated["backfilled"] = True
        updated["interpolated"] = False
        updated["source"] = "market_reconstructed"
        updated["outlier_reason"] = reason
        updated.pop("incomplete", None)
    else:
        updated["date"] = target_key
        updated["incomplete"] = True
        updated["interpolated"] = False
        updated["outlier_reason"] = reason
    return updated


def repair_corrupted_snapshots(
    snapshots: dict[str, dict[str, Any]],
    *,
    store_data: dict[str, Any] | None = None,
    yahoo_by_date: dict[str, dict[str, float]] | None = None,
    max_linear_gap: int = MAX_LINEAR_INTERP_GAP_DAYS,
) -> int:
    """Repair isolated 1-2 day dips/spikes linearly; reconstruct >=3 day gaps from Yahoo or mark incomplete."""
    if len(snapshots) < 3:
        return 0
    quarantine_q = (
        (store_data or {}).get("quarantine_queue")
        if isinstance(store_data, dict)
        else {}
    )
    keys = sorted(snapshots.keys())
    repaired = 0

    def _is_outlier(
        prev_s: dict[str, Any], cur_s: dict[str, Any], prev_nw: float
    ) -> bool:
        if prev_nw <= 1000:
            return False
        cur_nw = float(cur_s.get("net_worth") or cur_s.get("total_net_worth") or 0.0)
        if cur_nw < prev_nw * 0.65 or cur_nw > prev_nw * 1.15:
            return True
        prev_cash = float(prev_s.get("total_cash") or 0.0)
        cur_cash = float(cur_s.get("total_cash") or 0.0)
        return (
            prev_cash > 0 and cur_cash > prev_cash + 40000 and cur_cash > prev_cash * 3
        )

    i = 1
    while i < len(keys) - 1:
        prev_s = snapshots[keys[i - 1]]
        prev_nw = float(prev_s.get("net_worth") or prev_s.get("total_net_worth") or 0.0)
        cur_s = snapshots[keys[i]]
        if _is_outlier(prev_s, cur_s, prev_nw):
            rebound_idx: int | None = None
            for j in range(i + 1, min(len(keys), i + 22)):
                cand_s = snapshots[keys[j]]
                cand_nw = float(
                    cand_s.get("net_worth") or cand_s.get("total_net_worth") or 0.0
                )
                if prev_nw * 0.80 <= cand_nw <= prev_nw * 1.15:
                    rebound_idx = j
                    break
            if rebound_idx is not None:
                next_s = snapshots[keys[rebound_idx]]
                span = rebound_idx - (i - 1)
                gap_len = span - 1
                allow_linear = gap_len <= max_linear_gap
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
                    orig_nw = float(
                        orig.get("net_worth") or orig.get("total_net_worth") or 0.0
                    )
                    reason = "spike" if orig_nw > prev_nw else "dip"
                    if allow_linear:
                        frac = step / span
                        updated = dict(orig)
                        for fld in _CORE_FIELDS:
                            raw0 = prev_s.get(fld)
                            raw1 = next_s.get(fld)
                            if fld in _ASSET_CLASS_FIELDS and (
                                raw0 is None or raw1 is None
                            ):
                                updated[fld] = None
                                continue
                            v0 = float(raw0 or 0.0)
                            v1 = float(raw1 or 0.0)
                            updated[fld] = round(v0 + (v1 - v0) * frac, 2)
                        updated["interpolated"] = True
                        updated["outlier_reason"] = reason
                        updated.pop("incomplete", None)
                    else:
                        y_data = _lookup_yahoo_for_date(yahoo_by_date, target_key)
                        updated = _apply_reconstructed_day(
                            orig,
                            target_key,
                            prev_s=prev_s,
                            y_data=y_data,
                            reason=reason,
                        )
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

    if len(keys) >= 2:
        last_key = keys[-1]
        last_s = snapshots[last_key]
        prev_healthy: dict[str, Any] | None = None
        for k in reversed(keys[:-1][-14:]):
            cand = snapshots[k]
            if float(cand.get("net_worth") or cand.get("total_net_worth") or 0.0) > 1000:
                prev_healthy = cand
                break
        if prev_healthy is not None:
            p_nw = float(
                prev_healthy.get("net_worth")
                or prev_healthy.get("total_net_worth")
                or 0.0
            )
            p_dep = float(prev_healthy.get("total_depot") or 0.0)
            l_nw = float(
                last_s.get("net_worth") or last_s.get("total_net_worth") or 0.0
            )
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


def migrate_corrupted_snapshots(
    store_data: dict[str, Any],
    yahoo_by_date: dict[str, dict[str, float]] | None = None,
) -> set[str]:
    """Idempotent v2 migration repairing multi-day interpolated runs & frozen asset classes."""
    if int(store_data.get("snapshot_migration_version") or 0) >= SNAPSHOT_MIGRATION_VERSION:
        return set()
    snaps: dict[str, dict[str, Any]] = store_data.setdefault("snapshots", {})
    if not snaps:
        store_data["snapshot_migration_version"] = SNAPSHOT_MIGRATION_VERSION
        return set()

    keys = sorted(snaps.keys())
    dirty: set[str] = set()
    quarantine_q = store_data.get("quarantine_queue")

    # 1. Identify consecutive interpolated runs longer than MAX_LINEAR_INTERP_GAP_DAYS
    interp_to_fix: set[str] = set()
    run: list[str] = []
    for k in keys:
        if snaps[k].get("interpolated"):
            run.append(k)
        else:
            if len(run) > MAX_LINEAR_INTERP_GAP_DAYS:
                interp_to_fix.update(run)
            run = []
    if len(run) > MAX_LINEAR_INTERP_GAP_DAYS:
        interp_to_fix.update(run)

    # Also reconstruct any interpolated dip where Yahoo market history covers the exact date
    for k in keys:
        s = snaps[k]
        if s.get("interpolated") and yahoo_by_date and k in yahoo_by_date:
            interp_to_fix.add(k)

    for k in sorted(interp_to_fix):
        s = dict(snaps[k])
        y_data = _lookup_yahoo_for_date(yahoo_by_date, k)
        if y_data and float(y_data.get("total_depot") or 0.0) > 0:
            cash = round(float(s.get("total_cash") or 0.0), 2)
            dep_val = round(float(y_data["total_depot"]), 2)
            s["total_depot"] = dep_val
            s["net_worth"] = round(cash + dep_val, 2)
            for cls_f in _ASSET_CLASS_FIELDS:
                s[cls_f] = (
                    round(float(y_data[cls_f]), 2) if y_data.get(cls_f) is not None else None
                )
            s["backfilled"] = True
            s["interpolated"] = False
            s["source"] = "market_reconstructed"
            s.pop("outlier_reason", None)
            s.pop("incomplete", None)
        else:
            s["interpolated"] = False
            s["incomplete"] = True
        snaps[k] = s
        dirty.add(k)
        if isinstance(quarantine_q, dict):
            quarantine_q.pop(f"snapshot:{k}", None)

    # 2. Repair backfilled snapshots with frozen/mismatched asset-class totals or missing etc_total
    min_yahoo_date = min(yahoo_by_date.keys()) if yahoo_by_date else None
    for k in keys:
        s = snaps[k]
        if not s.get("backfilled"):
            continue
        dep_val = float(s.get("total_depot") or 0.0)
        has_all_vals = all(s.get(f) is not None for f in ("etfs_total", "stocks_total", "crypto_total"))
        cls_sum = sum(float(s.get(f) or 0.0) for f in _ASSET_CLASS_FIELDS) if has_all_vals else None
        needs_fix = (
            "etc_total" not in s
            or (cls_sum is not None and dep_val > 0 and abs(cls_sum - dep_val) > 1.0)
        )
        if not needs_fix:
            continue
        y_data = (
            _lookup_yahoo_for_date(yahoo_by_date, k)
            if yahoo_by_date and min_yahoo_date is not None and k >= min_yahoo_date
            else None
        )
        updated = dict(s)
        if y_data and float(y_data.get("total_depot") or 0.0) > 0:
            cash = round(float(updated.get("total_cash") or 0.0), 2)
            new_dep = round(float(y_data["total_depot"]), 2)
            updated["total_depot"] = new_dep
            updated["net_worth"] = round(cash + new_dep, 2)
            for cls_f in _ASSET_CLASS_FIELDS:
                updated[cls_f] = (
                    round(float(y_data[cls_f]), 2) if y_data.get(cls_f) is not None else None
                )
            updated["source"] = "market_reconstructed"
        else:
            for cls_f in _ASSET_CLASS_FIELDS:
                updated[cls_f] = None
        snaps[k] = updated
        dirty.add(k)

    store_data["snapshot_migration_version"] = SNAPSHOT_MIGRATION_VERSION
    return dirty
