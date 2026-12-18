"""Tests for Paperless-ngx invoice extraction and hybrid Finance Hub reconciliation."""

from __future__ import annotations

from custom_components.finance_hub.paperless_sync import (
    detect_payment_method,
    extract_invoice_metadata,
    reconcile_invoices_with_history,
)


class _DummyHistoryStore:
    def __init__(self, initial: list[dict]) -> None:
        self._txs = list(initial)

    def get_all_transactions(self) -> list[dict]:
        return list(self._txs)

    def upsert_transactions(
        self, account_id: str, txs: list[dict], source: str = ""
    ) -> None:
        by_id = {t["id"]: t for t in self._txs}
        for tx in txs:
            by_id[tx["id"]] = tx
        self._txs = list(by_id.values())


def test_extract_and_detect_payment_methods() -> None:
    doc = {
        "id": 42,
        "title": "Amazon Bestellung",
        "correspondent_name": "Amazon EU",
        "created": "2026-12-10",
        "content": "Rechnungsnummer: INV-99881\nZahlungsart: PayPal\nGesamtbetrag: 49,95 EUR",
    }
    meta = extract_invoice_metadata(doc, "https://docs.fabiseitz.de")
    assert meta is not None
    assert meta["amount"] == -49.95
    assert meta["payment_method"] == "paypal"
    assert meta["invoice_ref"] == "INV-99881"
    assert detect_payment_method("Bitte per SEPA Überweisung zahlen") == "sepa_transfer"
    assert detect_payment_method("Visa Kreditkarte belastet") == "credit_card"


def test_reconcile_delayed_paypal_and_pending() -> None:
    store = _DummyHistoryStore(
        [
            {
                "id": "fints_1",
                "account_id": "giro_1",
                "date": "2026-12-13",
                "amount": -49.95,
                "currency": "EUR",
                "applicant_name": "PayPal Europe S.a.r.l.",
                "purpose": "PAYPAL *AMAZON EU",
                "source": "fints",
            }
        ]
    )
    invoices = [
        {
            "paperless_doc_id": 42,
            "paperless_url": "https://docs.fabiseitz.de/documents/42/details",
            "title": "Amazon Bestellung",
            "merchant": "Amazon EU",
            "amount": -49.95,
            "currency": "EUR",
            "date": "2026-12-10",
            "payment_method": "paypal",
            "invoice_ref": "INV-99881",
        },
        {
            "paperless_doc_id": 43,
            "paperless_url": "https://docs.fabiseitz.de/documents/43/details",
            "title": "Stadtwerke Strom",
            "merchant": "Stadtwerke",
            "amount": -120.00,
            "currency": "EUR",
            "date": "2026-12-17",
            "payment_method": "sepa_transfer",
            "invoice_ref": "SW-2026",
        },
    ]
    stats = reconcile_invoices_with_history(invoices, store)
    assert stats["matched"] == 1
    assert stats["pending_created"] == 1
    by_id = {t["id"]: t for t in store.get_all_transactions()}
    assert by_id["fints_1"]["paperless_doc_id"] == 42
    assert by_id["paperless_43"]["status"] == "pending"
