"""Confidence-scored cross-account transfer pairing, reimbursements, and Unclear review queue."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from datetime import date
from typing import Any

from .smart_recurring import normalize_merchant_key

WINDOW_DAYS = 5
AUTO_PAIR_SCORE = 80
ASK_PAIR_SCORE = 55

_TRANSFER_KEYWORDS = (
    "umbuchung",
    "übertrag",
    "uebertrag",
    "eigene",
    "einzahlung",
    "auszahlung",
    "transfer",
    "payment",
    "kartenausgleich",
)
_PAYPAL_SETTLEMENT_WORDS = frozenset(
    {
        "paypal",
        "bank",
        "bankkonto",
        "konto",
        "account",
        "pp",
        "lastschrift",
        "bankgutschrift",
        "gutschrift",
        "guthaben",
        "aufladung",
        "abbuchung",
        "allgemeine",
        "withdrawal",
        "deposit",
        "auf",
        "vom",
        "von",
        "aufs",
        "to",
        "from",
        "your",
        *_TRANSFER_KEYWORDS,
    }
)
_WORD_RE = re.compile(r"[^\W\d_]+")
_UNCATEGORIZED = frozenset({"", "Other", "Other Income", "Sonstiges"})


def _parse_iso(val: Any) -> date | None:
    s = str(val or "")[:10]
    if len(s) != 10:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _norm_iban(val: Any) -> str:
    return str(val or "").replace(" ", "").upper().strip()


def _is_paypal_account(acc: dict[str, Any]) -> bool:
    hay = f"{acc.get('id', '')} {acc.get('name', '')} {acc.get('bank', '')} {acc.get('source', '')}".lower()
    return "paypal" in hay


def _paypal_settlement_score(
    a: dict[str, Any], b: dict[str, Any], acc_map: dict[str, dict[str, Any]], gap_days: int
) -> int:
    acc_a = acc_map.get(str(a.get("account_id") or ""), {})
    acc_b = acc_map.get(str(b.get("account_id") or ""), {})
    if _is_paypal_account(acc_a) and not _is_paypal_account(acc_b):
        bank_tx, pp_tx = b, a
    elif _is_paypal_account(acc_b) and not _is_paypal_account(acc_a):
        bank_tx, pp_tx = a, b
    else:
        return 0
    if "paypal" not in f"{bank_tx.get('applicant_name', '')} {bank_tx.get('purpose', '')}".lower():
        return 0
    party = str(pp_tx.get("applicant_name") or "").strip().lower()
    text = party or str(pp_tx.get("purpose") or "").lower()
    words = set(_WORD_RE.findall(text))
    if party.startswith("paypal europe") or (words and words <= _PAYPAL_SETTLEMENT_WORDS):
        return AUTO_PAIR_SCORE + 2 * (WINDOW_DAYS - gap_days)
    return ASK_PAIR_SCORE


def score_transfer_pair(
    tx_out: dict[str, Any],
    tx_in: dict[str, Any],
    accounts: dict[str, dict[str, Any]],
    known_merchant_keys: set[str] | None = None,
) -> int:
    """Return 0..100+ confidence score that tx_out and tx_in are sides of the same internal transfer."""
    acc_out_id = str(tx_out.get("account_id") or "")
    acc_in_id = str(tx_in.get("account_id") or "")
    if not acc_out_id or not acc_in_id or acc_out_id == acc_in_id:
        return 0
    amt_out = float(tx_out.get("amount") or 0.0)
    amt_in = float(tx_in.get("amount") or 0.0)
    if amt_out >= 0 or amt_in <= 0 or abs(amt_out + amt_in) >= 0.01:
        return 0
    d_out, d_in = _parse_iso(tx_out.get("date")), _parse_iso(tx_in.get("date"))
    if d_out is None or d_in is None:
        return 0
    gap = abs((d_out - d_in).days)
    if gap > WINDOW_DAYS:
        return 0

    score = 40 + (10 if gap <= 1 else -4 * (gap - 1))
    if bool(tx_out.get("is_internal")) or bool(tx_in.get("is_internal")):
        score += 25

    acc_out = accounts.get(acc_out_id, {})
    acc_in = accounts.get(acc_in_id, {})
    iban_out, iban_in = _norm_iban(acc_out.get("iban")), _norm_iban(acc_in.get("iban"))
    if (iban_in and _norm_iban(tx_out.get("counterparty_iban")) == iban_in) or (
        iban_out and _norm_iban(tx_in.get("counterparty_iban")) == iban_out
    ):
        score += 30

    merchants = known_merchant_keys or set()
    for tx, other_acc in ((tx_out, acc_in), (tx_in, acc_out)):
        hay = f"{tx.get('applicant_name', '')} {tx.get('purpose', '')}".lower()
        other_name = str(other_acc.get("name") or other_acc.get("bank") or "").lower().strip()
        if (len(other_name) >= 3 and other_name in hay) or any(kw in hay for kw in _TRANSFER_KEYWORDS):
            score += 10
        mk = normalize_merchant_key(tx)
        if not bool(tx.get("is_internal")) and mk and mk in merchants:
            score -= 30

    return max(score, _paypal_settlement_score(tx_out, tx_in, accounts, gap), 0)


def compute_transfer_pairing(
    transactions: list[dict[str, Any]],
    accounts: list[dict[str, Any]] | dict[str, dict[str, Any]],
    stored_pairs: list[dict[str, Any]] | None = None,
    rejected_pairs: list[str] | set[str] | None = None,
    known_merchant_keys: set[str] | None = None,
) -> dict[str, Any]:
    """Match opposite cross-account transfers into auto-paired and uncertain review pairs."""
    acc_map = (
        accounts
        if isinstance(accounts, dict)
        else {str(a.get("id") or a.get("account_id") or ""): a for a in accounts if isinstance(a, dict)}
    )
    rejected = set(rejected_pairs or [])
    paired_ids: set[str] = set()
    auto_pairs: list[dict[str, Any]] = []

    for pair in stored_pairs or []:
        oid = str(pair.get("out_id") or "")
        iid = str(pair.get("in_id") or "")
        if oid and iid:
            paired_ids.update((oid, iid))
            auto_pairs.append({"out_id": oid, "in_id": iid, "score": 100, "manual": bool(pair.get("manual"))})

    in_by_amt: dict[int, list[dict[str, Any]]] = defaultdict(list)
    unpaired_out: list[dict[str, Any]] = []
    for tx in transactions:
        tid = str(tx.get("id") or "")
        if not tid or tid in paired_ids:
            continue
        amt = float(tx.get("amount") or 0.0)
        if amt > 0:
            in_by_amt[round(amt * 100)].append(tx)
        elif amt < 0:
            unpaired_out.append(tx)

    candidates: list[tuple[int, dict[str, Any], dict[str, Any]]] = []
    for tx_out in unpaired_out:
        key = round(abs(float(tx_out.get("amount") or 0.0)) * 100)
        oid = str(tx_out.get("id") or "")
        scored = []
        for tx_in in in_by_amt.get(key, []):
            iid = str(tx_in.get("id") or "")
            if f"{oid}|{iid}" in rejected or f"{iid}|{oid}" in rejected:
                continue
            sc = score_transfer_pair(tx_out, tx_in, acc_map, known_merchant_keys)
            if sc >= ASK_PAIR_SCORE:
                scored.append((sc, tx_in))
        if not scored:
            continue
        scored.sort(key=lambda x: -x[0])
        best_score, best_in = scored[0]
        if len(scored) > 1 and scored[1][0] >= best_score - 5:
            best_score = min(best_score, AUTO_PAIR_SCORE - 1)
        candidates.append((best_score, tx_out, best_in))

    candidates.sort(key=lambda x: -x[0])
    used: set[str] = set(paired_ids)
    uncertain_pairs: list[dict[str, Any]] = []
    for sc, tx_out, tx_in in candidates:
        oid, iid = str(tx_out.get("id") or ""), str(tx_in.get("id") or "")
        if oid in used or iid in used:
            continue
        used.update((oid, iid))
        entry = {
            "out_id": oid,
            "in_id": iid,
            "score": sc,
            "amount": round(abs(float(tx_out.get("amount") or 0.0)), 2),
            "out_date": str(tx_out.get("date") or "")[:10],
            "in_date": str(tx_in.get("date") or "")[:10],
            "out_account": str(tx_out.get("account_id") or ""),
            "in_account": str(tx_in.get("account_id") or ""),
            "out_name": str(tx_out.get("applicant_name") or tx_out.get("purpose") or "")[:60],
            "in_name": str(tx_in.get("applicant_name") or tx_in.get("purpose") or "")[:60],
        }
        if sc >= AUTO_PAIR_SCORE:
            paired_ids.update((oid, iid))
            auto_pairs.append({**entry, "manual": False})
        else:
            uncertain_pairs.append(entry)

    return {
        "paired_ids": paired_ids,
        "auto_pairs": auto_pairs,
        "uncertain_pairs": uncertain_pairs,
    }


def apply_reimbursement_adjustment(
    tx: dict[str, Any],
    reimbursements: dict[str, Any] | None,
    *,
    by_category: dict[str, float],
    default_category: str,
) -> tuple[bool, float]:
    """If tx is marked as a reimbursement, reduce category expenses and return (True, amount)."""
    if not reimbursements:
        return False, 0.0
    tx_id = str(tx.get("id") or "")
    info = reimbursements.get(tx_id)
    amt = float(tx.get("amount") or 0.0)
    if not isinstance(info, dict) or amt <= 0:
        return False, 0.0
    target_cat = str(info.get("category") or default_category or "Other")
    by_category[target_cat] = max(0.0, by_category.get(target_cat, 0.0) - amt)
    return True, amt


def build_unclear_queue(
    transactions: list[dict[str, Any]],
    uncertain_pairs: list[dict[str, Any]],
    hidden_merchants: list[str] | set[str] | None,
    categorize_fn: Callable[[dict[str, Any]], str],
    paired_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Group uncertain transfer pairs and uncategorized merchants for user review."""
    hidden = {str(h).strip().lower() for h in (hidden_merchants or []) if str(h).strip()}
    paired = paired_ids or set()
    groups: dict[str, dict[str, Any]] = {}
    for tx in transactions:
        tid = str(tx.get("id") or "")
        if bool(tx.get("is_internal")) or tid in paired:
            continue
        cat = categorize_fn(tx)
        if cat not in _UNCATEGORIZED:
            continue
        mk = normalize_merchant_key(tx)
        if not mk or mk in hidden:
            continue
        amt = float(tx.get("amount") or 0.0)
        grp = groups.setdefault(
            mk,
            {
                "merchant_key": mk,
                "name": str(tx.get("applicant_name") or tx.get("purpose") or mk.title())[:60],
                "count": 0,
                "total_amount": 0.0,
                "latest_date": "",
                "sample_tx_ids": [],
            },
        )
        grp["count"] += 1
        grp["total_amount"] = round(grp["total_amount"] + abs(amt), 2)
        ds = str(tx.get("date") or "")[:10]
        if ds > grp["latest_date"]:
            grp["latest_date"] = ds
        if len(grp["sample_tx_ids"]) < 5:
            grp["sample_tx_ids"].append(tid)

    uncat_list = sorted(groups.values(), key=lambda g: g["total_amount"], reverse=True)[:50]
    return {
        "uncertain_transfers": uncertain_pairs,
        "uncategorized_merchants": uncat_list,
        "hidden_merchants": sorted(hidden),
        "total_count": len(uncertain_pairs) + len(uncat_list),
    }
