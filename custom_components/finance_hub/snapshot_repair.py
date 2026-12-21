"""Quarantine recording and snapshot outlier repair helpers."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any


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
        prev_nw = float(prev_s.get("net_worth") or 0.0)
        cur_s = snapshots[keys[i]]
        if _is_outlier(prev_s, cur_s, prev_nw):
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
