"""MoneyManager live-window, split-sum, card/FX, and fuzzy salary dedup helpers."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from itertools import combinations
from typing import Any

_LIVE_BANK_SOURCES = frozenset({"fints", "enable_banking", "psd2"})
_KEEP_UNMATCHED_MARKERS = (
    "barzahlung",
    "bargeld",
    "cash",
    "wallet",
    "kreditkarte",
    "credit",
    "visa",
    "mastercard",
)
_DROP_UNMATCHED_MARKERS = (
    "giro",
    "bank",
    "ing",
    "paypal",
    "gpay",
    "google pay",
    "revolut",
    "trade republic",
)
_SALARY_KEYWORDS = ("gehalt", "lohn", "salary", "entgelt", "bezüge")
_SECURITIES_MARKERS = (
    "wp.abrechnung",
    "wertpapierabrechnung",
    "verkauf isin",
    "kauf isin",
)
_CARD_MARKERS = ("kreditkarte", "credit", "visa", "mastercard")
_CARD_BANK_MARKERS = ("card", "revolut", "visa", "mastercard")


def _is_live_bank_source(source: str) -> bool:
    s = source.strip().lower()
    return s in _LIVE_BANK_SOURCES or "psd2" in s


def compute_live_bank_window(
    non_mm_txs: list[dict[str, Any]],
) -> tuple[int | None, int | None]:
    """Return (min_ord, max_ord) across live FinTS/PSD2 bank transactions."""
    ords: list[int] = []
    for tx in non_mm_txs:
        if not _is_live_bank_source(str(tx.get("source") or "")):
            continue
        ds = str(tx.get("date") or "")[:10]
        if not ds:
            continue
        try:
            ords.append(date.fromisoformat(ds).toordinal())
        except ValueError:
            continue
    if not ords:
        return None, None
    return min(ords), max(ords)


def _kaufumsatz_diff(c_dt: str, c_txt: str, date_str: str, date_diff_fn: Any) -> int:
    dd = abs(date_diff_fn(c_dt, date_str))
    if dd > 2:
        m_ku = re.search(r"kaufumsatz\s*(\d{2})\.(\d{2})", c_txt)
        if m_ku and len(c_dt) >= 4 and c_dt[:4].isdigit():
            ku_dt = f"{c_dt[:4]}-{m_ku.group(2)}-{m_ku.group(1)}"
            dd = min(dd, abs(date_diff_fn(ku_dt, date_str)))
    return dd


def apply_mm_enrichment(primary: dict[str, Any], mm_tx: dict[str, Any]) -> None:
    """Copy missing display/category/note metadata from a matched MM tx onto a bank tx."""
    mm_name = str(mm_tx.get("applicant_name") or "").strip()
    mm_cat = str(mm_tx.get("mm_category") or "").strip()
    mm_note = str(mm_tx.get("purpose") or "").strip()
    c_app = str(primary.get("applicant_name") or "").strip()
    if mm_name and (not c_app or c_app.upper().startswith(("DE", "VISA"))):
        primary["display_name"] = mm_name
    if mm_cat and not primary.get("mm_category"):
        primary["mm_category"] = mm_cat
    if mm_note and not primary.get("mm_note"):
        primary["mm_note"] = mm_note
    if mm_tx.get("payment_method") and not primary.get("payment_method"):
        primary["payment_method"] = str(mm_tx["payment_method"])
    if mm_tx.get("detail") and not primary.get("detail"):
        primary["detail"] = str(mm_tx["detail"])
    if mm_tx.get("book") and not primary.get("book"):
        primary["book"] = str(mm_tx["book"])
    primary["enriched_from"] = "moneymanager"


def match_mm_splits(
    mm_txs: list[tuple[int, dict[str, Any]]],
    non_mm_by_ord: dict[int, list[tuple[bool, float, str, dict[str, Any]]]],
    date_diff_fn: Any,
) -> tuple[set[int], dict[str, list[dict[str, Any]]]]:
    """Pre-pass matching 2-6 same-sign MM txs summing to one non-MM tx within 0.02 EUR & +-3d."""
    groups: dict[tuple[str, int, int], list[tuple[int, dict[str, Any]]]] = defaultdict(
        list
    )
    for idx, tx in mm_txs:
        ds = str(tx.get("date") or "")[:10]
        amt = round(float(tx.get("amount") or 0.0), 2)
        if not ds or amt == 0.0:
            continue
        try:
            d_ord = date.fromisoformat(ds).toordinal()
        except ValueError:
            continue
        acc = str(tx.get("account_id") or tx.get("payment_method") or "").lower()
        sign = 1 if amt > 0 else -1
        groups[(acc, sign, d_ord)].append((idx, tx))

    matched_indices: set[int] = set()
    enrichments: dict[str, list[dict[str, Any]]] = {}
    used_primary_ids: set[int] = set()

    # Build day-clustered windows (same day + +-1d) for each (acc, sign)
    by_acc_sign: dict[tuple[str, int], dict[int, list[tuple[int, dict[str, Any]]]]] = (
        defaultdict(dict)
    )
    for (acc, sign, d_ord), items in groups.items():
        by_acc_sign[(acc, sign)][d_ord] = items

    for (_, sign), day_map in by_acc_sign.items():
        for d_ord in sorted(day_map.keys()):
            cluster = [
                (i, t)
                for off in (0, 1)
                for i, t in day_map.get(d_ord + off, ())
                if i not in matched_indices
            ]
            if len(cluster) < 2:
                continue
            # Cap subset search to avoid combinatorial blow-up
            cluster_sorted = sorted(
                cluster, key=lambda x: abs(float(x[1].get("amount") or 0.0)), reverse=True
            )[:10]
            cands: list[tuple[float, dict[str, Any]]] = []
            for off in range(-3, 4):
                for _, c_amt, _, cand in non_mm_by_ord.get(d_ord + off, ()):
                    if id(cand) in used_primary_ids:
                        continue
                    if (sign < 0 and c_amt < 0) or (sign > 0 and c_amt > 0):
                        cands.append((c_amt, cand))
            if not cands:
                continue

            found = False
            for c_amt, cand in cands:
                c_dt = str(cand.get("date") or "")[:10]
                max_k = min(6, len(cluster_sorted))
                for k in range(2, max_k + 1):
                    for combo in combinations(cluster_sorted, k):
                        # Require at least one tx from anchor d_ord so +-1d pairs stay anchored
                        combo_ords = [
                            date.fromisoformat(str(t.get("date") or "")[:10]).toordinal()
                            for _, t in combo
                        ]
                        if d_ord not in combo_ords:
                            continue
                        if any(
                            abs(date_diff_fn(c_dt, str(t.get("date") or "")[:10])) > 3
                            for _, t in combo
                        ):
                            continue
                        s_amt = round(
                            sum(float(t.get("amount") or 0.0) for _, t in combo), 2
                        )
                        if abs(s_amt - c_amt) <= 0.02:
                            combo_txs = [t for _, t in combo]
                            for idx_m, _ in combo:
                                matched_indices.add(idx_m)
                            used_primary_ids.add(id(cand))
                            cats = [
                                str(t.get("mm_category") or "").strip()
                                for t in combo_txs
                                if str(t.get("mm_category") or "").strip()
                            ]
                            notes = [
                                str(t.get("purpose") or t.get("applicant_name") or "").strip()
                                for t in combo_txs
                                if str(t.get("purpose") or t.get("applicant_name") or "").strip()
                            ]
                            if cats and not cand.get("mm_category"):
                                cand["mm_category"] = cats[0]
                            if notes and not cand.get("mm_note"):
                                cand["mm_note"] = " | ".join(dict.fromkeys(notes))
                            cand["enriched_from"] = "moneymanager"
                            cand["dedup_reason"] = "mm_split_sum"
                            enrichments[str(cand.get("id") or id(cand))] = combo_txs
                            found = True
                            break
                    if found:
                        break
                if found:
                    break
    return matched_indices, enrichments


def find_mm_primary_match(
    tx: dict[str, Any],
    target_ord: int,
    mm_tokens: set[str],
    is_mm_paypal: bool,
    non_mm_by_ord: dict[int, list[tuple[bool, float, str, dict[str, Any]]]],
    date_diff_fn: Any,
) -> dict[str, Any] | None:
    """Find best non-MM bank transaction matching a MoneyManager entry."""
    date_str = str(tx.get("date") or "")[:10]
    amt = round(float(tx.get("amount") or 0.0), 2)
    mm_name = str(tx.get("applicant_name") or "").strip()
    mm_note = str(tx.get("purpose") or "").strip()
    mm_pay = f"{tx.get('account_id', '')} {tx.get('payment_method', '')}".lower()
    is_mm_card = any(m in mm_pay for m in _CARD_MARKERS)
    mm_txt_low = f"{mm_name} {mm_note}".lower()
    mm_has_sec = any(m in mm_txt_low for m in _SECURITIES_MARKERS)
    mm_is_salary = amt > 500 and any(kw in mm_txt_low for kw in _SALARY_KEYWORDS)

    window_cands: list[tuple[int, float, str, dict[str, Any]]] = []
    for d_ord in range(target_ord - 5, target_ord + 6):
        for is_pp, c_amt, c_txt, cand in non_mm_by_ord.get(d_ord, ()):
            pp_rank = 0 if (is_mm_paypal and is_pp) else 1
            window_cands.append((pp_rank, c_amt, c_txt, cand))
    if is_mm_paypal and len(window_cands) > 1:
        window_cands.sort(key=lambda item: item[0])

    # Prefer explicit salary bookings before generic inflows when matching salary MM rows
    if mm_is_salary:
        for _, c_amt, c_txt, cand in window_cands:
            if not mm_has_sec and any(m in c_txt for m in _SECURITIES_MARKERS):
                continue
            c_dt = str(cand.get("date") or "")[:10]
            dd = _kaufumsatz_diff(c_dt, c_txt, date_str, date_diff_fn)
            if (
                c_amt > 500
                and dd <= 4
                and abs(c_amt - amt) <= abs(amt) * 0.03
                and any(kw in c_txt for kw in _SALARY_KEYWORDS)
            ):
                return cand

    for _, c_amt, c_txt, cand in window_cands:
        is_sec_cand = not mm_has_sec and any(m in c_txt for m in _SECURITIES_MARKERS)
        c_dt = str(cand.get("date") or "")[:10]
        dd = _kaufumsatz_diff(c_dt, c_txt, date_str, date_diff_fn)
        if abs(c_amt - amt) <= 0.01 and dd <= 4:
            return cand
        if is_sec_cand:
            continue
        if abs(c_amt - amt) <= 0.50 and dd <= 4 and mm_tokens:
            if any(tok in c_txt for tok in mm_tokens):
                return cand
        # Card / FX match: wider tolerance (<= max(0.50, 2%)) for card payments
        if (
            is_mm_card
            and dd <= 5
            and amt != 0
            and ((amt < 0 and c_amt < 0) or (amt > 0 and c_amt > 0))
            and abs(c_amt - amt) <= max(0.50, abs(amt) * 0.02)
        ):
            if (mm_tokens and any(tok in c_txt for tok in mm_tokens)) or (
                dd <= 2 and any(m in c_txt for m in _CARD_BANK_MARKERS)
            ):
                return cand
        # Fuzzy salary match (+-3%, +-4d) — never match securities settlements
        if (
            amt > 500
            and c_amt > 500
            and dd <= 4
            and abs(c_amt - amt) <= abs(amt) * 0.03
            and (mm_is_salary or any(kw in c_txt for kw in _SALARY_KEYWORDS))
        ):
            return cand
        # Annual 12M split-linker: e.g. MM 9.04 EUR ("108,43€" / "12M") vs bank debit -108.43 EUR
        if (
            amt < 0
            and c_amt < 0
            and dd <= 4
            and abs(c_amt - amt * 12) <= 0.50
            and (
                "12m" in mm_txt_low
                or "jahres" in mm_txt_low
                or f"{abs(c_amt):.2f}".replace(".", ",") in mm_note
                or f"{abs(c_amt):.2f}" in mm_note
            )
        ):
            cand["amortize_months"] = 12
            cand["dedup_reason"] = "annual_split_linked"
            return cand
    return None


def should_drop_unmatched_mm_in_live_window(
    tx: dict[str, Any],
    target_ord: int,
    live_window: tuple[int | None, int | None],
) -> bool:
    """Drop unmatched bank-covered MM channels inside the live FinTS/PSD2 sync window."""
    min_ord, max_ord = live_window
    if min_ord is None or max_ord is None:
        return False
    if not (min_ord <= target_ord <= max_ord + 2):
        return False
    pay = f"{tx.get('account_id', '')} {tx.get('payment_method', '')}".lower()
    if any(m in pay for m in _KEEP_UNMATCHED_MARKERS):
        return False
    return any(m in pay for m in _DROP_UNMATCHED_MARKERS)
