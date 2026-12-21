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

    def remove_transactions(self, tx_ids: list[str]) -> int:
        before = len(self._txs)
        self._txs = [t for t in self._txs if t["id"] not in set(tx_ids)]
        return before - len(self._txs)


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


def test_custom_fields_lohnabrechnung_and_stale_pending_cleanup() -> None:
    cf_map = {
        1: "Bruttobetrag",
        2: "Nettobetrag",
        3: "MwSt-Betrag",
        4: "Rechnungsnummer",
        5: "IBAN",
        6: "USt-IdNr.",
        7: "Beleg-OCR Status",
    }
    invoice_doc = {
        "id": 79,
        "title": "Oracle Cloud Infrastructure - Rechnung - 370280739",
        "correspondent_name": "Oracle Deutschland B.V.",
        "document_type_name": "Rechnung",
        "created": "2026-11-30",
        "content": "Credit Card Payment Submitted",
        "custom_fields": [
            {"field": 1, "value": "EUR0.88"},
            {"field": 2, "value": "EUR0.74"},
            {"field": 3, "value": "EUR0.14"},
            {"field": 4, "value": "370280739"},
            {"field": 5, "value": "DE93500109000051959047"},
            {"field": 6, "value": "DE129430206"},
            {"field": 7, "value": "verified"},
        ],
    }
    inv_meta = extract_invoice_metadata(
        invoice_doc, "https://docs.fabiseitz.de", custom_fields=cf_map
    )
    assert inv_meta is not None
    assert inv_meta["amount"] == -0.88
    assert inv_meta["gross_amount"] == 0.88
    assert inv_meta["net_amount"] == 0.74
    assert inv_meta["vat_amount"] == 0.14
    assert inv_meta["invoice_ref"] == "370280739"
    assert inv_meta["vendor_tax_id"] == "DE129430206"

    salary_doc = {
        "id": 88,
        "title": "ACME GmbH - Lohnabrechnung - 11.2026",
        "correspondent_name": "ACME GmbH",
        "document_type_name": "Lohnabrechnung",
        "created": "2026-11-28",
        "content": "Abrechnungsmonat: 11.2026\nSteuerklasse: I\nSteuern: 650,00\nSozialabgaben: 550,00",
        "custom_fields": [
            {"field": 1, "value": "EUR4000.00"},
            {"field": 2, "value": "EUR2800.00"},
        ],
    }
    sal_meta = extract_invoice_metadata(
        salary_doc, "https://docs.fabiseitz.de", custom_fields=cf_map
    )
    assert sal_meta is not None
    assert sal_meta["amount"] == 2800.00
    assert sal_meta["gross_salary"] == 4000.00
    assert sal_meta["net_salary"] == 2800.00
    assert sal_meta["total_taxes"] == 650.00
    assert sal_meta["total_social"] == 550.00
    assert sal_meta["tax_class"] == "I"

    statement_doc = {
        "id": 89,
        "title": "DKB - Kontoauszug - 11/2026",
        "document_type_name": "Kontoauszug",
        "created": "2026-11-30",
        "content": "Alter Saldo 1000,00 EUR Neuer Saldo 1200,00 EUR",
    }
    assert (
        extract_invoice_metadata(
            statement_doc, "https://docs.fabiseitz.de", custom_fields=cf_map
        )
        is None
    )

    store = _DummyHistoryStore(
        [
            {
                "id": "paperless_79",
                "account_id": "paperless:pending",
                "date": "2026-11-30",
                "amount": -0.74,
                "currency": "EUR",
                "source": "paperless_pending",
                "paperless_doc_id": 79,
            },
            {
                "id": "fints_oracle",
                "account_id": "giro_1",
                "date": "2026-12-01",
                "amount": -0.88,
                "currency": "EUR",
                "applicant_name": "ORACLE",
                "purpose": "370280739",
                "source": "fints",
            },
            {
                "id": "fints_salary",
                "account_id": "giro_1",
                "date": "2026-11-29",
                "amount": 2800.00,
                "currency": "EUR",
                "applicant_name": "ACME GmbH",
                "purpose": "GEHALT 11/2026",
                "source": "fints",
            },
        ]
    )
    stats = reconcile_invoices_with_history([inv_meta, sal_meta], store)
    assert stats["matched"] == 2
    by_id = {t["id"]: t for t in store.get_all_transactions()}
    assert "paperless_79" not in by_id
    assert by_id["fints_oracle"]["gross_amount"] == 0.88
    assert by_id["fints_salary"]["gross_salary"] == 4000.00
    assert by_id["fints_salary"]["net_salary"] == 2800.00


def test_lookup_resolution_one_to_one_locking_and_orphan_cleanup() -> None:
    from custom_components.finance_hub.paperless_sync import resolve_document_lookups

    maps = {
        "correspondents": {10: "Getsafe"},
        "document_types": {6: "Rechnung", 12: "Steuerbescheid"},
        "tags": {77: "steuer:2025"},
    }
    raw_doc = {
        "id": 201,
        "title": "Getsafe 01/2025",
        "correspondent": 10,
        "document_type": 6,
        "tags": [77],
    }
    resolved = resolve_document_lookups(raw_doc, maps)
    assert resolved["correspondent_name"] == "Getsafe"
    assert resolved["document_type_name"] == "Rechnung"
    assert resolved["tags_names"] == ["steuer:2025"]

    raw_tax = {
        "id": 242,
        "title": "Bescheid 2025",
        "document_type": 12,
        "content": "Betrag 500,00 EUR",
    }
    assert (
        extract_invoice_metadata(
            resolve_document_lookups(raw_tax, maps), "https://docs.fabiseitz.de"
        )
        is None
    )

    store = _DummyHistoryStore(
        [
            {
                "id": "orphan_1",
                "account_id": "paperless:pending",
                "date": "2026-12-01",
                "amount": -0.88,
                "applicant_name": "Oracle Cloud 370280739",
                "purpose": "Oracle",
                "source": "paperless_pending",
            },
            {
                "id": "fints_ora",
                "account_id": "DE51",
                "date": "2026-12-03",
                "amount": -0.88,
                "applicant_name": "VISA ORACLE",
                "purpose": "370280739",
                "source": "fints",
            },
            {
                "id": "mm_gs1",
                "account_id": "mm:Giro",
                "date": "2025-01-02",
                "amount": -4.13,
                "applicant_name": "Getsafe",
                "purpose": "Haftpflicht",
                "source": "moneymanager",
            },
            {
                "id": "mm_gs2",
                "account_id": "mm:Giro",
                "date": "2025-01-05",
                "amount": -4.13,
                "applicant_name": "Getsafe",
                "purpose": "Haftpflicht",
                "source": "moneymanager",
            },
        ]
    )
    invs = [
        {
            "paperless_doc_id": 79,
            "paperless_url": "u/79",
            "title": "Oracle Cloud",
            "merchant": "Oracle",
            "amount": -0.88,
            "currency": "EUR",
            "date": "2026-11-30",
            "payment_method": "credit_card",
            "invoice_ref": "370280739",
        },
        {
            "paperless_doc_id": 201,
            "paperless_url": "u/201",
            "title": "Getsafe 01",
            "merchant": "Getsafe",
            "amount": -4.13,
            "currency": "EUR",
            "date": "2025-01-01",
            "payment_method": "sepa_transfer",
            "invoice_ref": "",
        },
        {
            "paperless_doc_id": 202,
            "paperless_url": "u/202",
            "title": "Getsafe 02",
            "merchant": "Getsafe",
            "amount": -4.13,
            "currency": "EUR",
            "date": "2025-01-04",
            "payment_method": "sepa_transfer",
            "invoice_ref": "",
        },
    ]
    stats = reconcile_invoices_with_history(invs, store)
    assert stats["matched"] == 3
    assert stats["stale_removed"] == 1
    by_id = {t["id"]: t for t in store.get_all_transactions()}
    assert "orphan_1" not in by_id
    assert by_id["mm_gs1"]["paperless_doc_id"] != by_id["mm_gs2"]["paperless_doc_id"]


def test_rejects_date_as_amount_and_amount_only_false_match() -> None:
    transdev = {
        "id": 229,
        "title": "Abobestätigung Deutschlandticket",
        "correspondent_name": "Transdev Vertrieb GmbH",
        "created": "2025-11-25",
        "content": "Betrag wird abgebucht am 25.11.2025\nGesamtbetrag: 58,00 EUR",
    }
    meta = extract_invoice_metadata(transdev, "https://docs.fabiseitz.de")
    assert meta is not None
    assert meta["amount"] == -58.00

    store = _DummyHistoryStore(
        [
            {
                "id": "aldi_1",
                "account_id": "mm:GPay",
                "date": "2024-10-28",
                "amount": -4.13,
                "applicant_name": "Aldi",
                "purpose": "Aldi",
                "source": "moneymanager",
            },
        ]
    )
    gs_old = {
        "paperless_doc_id": 155,
        "paperless_url": "u/155",
        "title": "Getsafe Haftpflicht 10/2024",
        "merchant": "Getsafe",
        "amount": -4.13,
        "currency": "EUR",
        "date": "2024-10-27",
        "payment_method": "unknown",
        "invoice_ref": "",
    }
    stats = reconcile_invoices_with_history([gs_old], store, pending_max_age_days=90)
    assert stats["matched"] == 0
    assert stats["pending_created"] == 0

    stats_all = reconcile_invoices_with_history([gs_old], store, pending_max_age_days=0)
    assert stats_all["pending_created"] == 1


def test_netcup_hyphenated_invoice_ref_extraction() -> None:
    netcup_doc = {
        "id": 223,
        "title": "netcup Rechnung Domain fabiseitz.de",
        "correspondent_name": "netcup GmbH",
        "document_type_name": "Rechnung",
        "created": "2025-12-21",
        "content": (
            "netcup GmbH\nDatum 21.12.2025\nKunden-Nr. 254218\n"
            "Rechnungs-Nr. nc-4771469\n"
            "Zwischensumme 1,32 EUR\nzzgl. 19% MwSt. 0,25 EUR\n"
            "Rechnungsbetrag 1,57 EUR"
        ),
    }
    meta = extract_invoice_metadata(netcup_doc, "https://docs.fabiseitz.de")
    assert meta is not None
    assert meta["merchant"] == "netcup GmbH"
    assert meta["amount"] == -1.57
    assert meta["date"] == "2025-12-21"
    assert meta["invoice_ref"] == "nc-4771469"
