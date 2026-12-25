"""Tests for the optional Mail Hub invoice/order data source in Finance Hub."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from custom_components.finance_hub.mail_hub_source import (
    async_fetch_mail_hub_documents,
    is_mail_hub_available,
)


async def test_mail_hub_unavailable_returns_empty() -> None:
    hass = MagicMock()
    hass.services.has_service.return_value = False
    assert is_mail_hub_available(hass) is False
    assert await async_fetch_mail_hub_documents(hass) == []


async def test_mail_hub_fetches_deduplicates_and_maps() -> None:
    hass = MagicMock()
    hass.services.has_service.return_value = True
    hass.services.async_call = AsyncMock(
        side_effect=[
            {
                "messages": [
                    {
                        "account_id": "a1",
                        "account_label": "Gmail",
                        "provider": "gmail_imap",
                        "uid": "10",
                        "subject": "Rechnung #2026-01",
                        "sender": "billing@example.org",
                        "date": "2026-12-25T10:00:00Z",
                        "snippet": "49,99 EUR",
                        "amount_hint": "49,99 EUR",
                        "order_hint": "2026-01",
                    }
                ]
            },
            {
                "messages": [
                    {
                        "account_id": "a1",
                        "uid": "10",  # duplicate across presets
                        "subject": "Rechnung #2026-01",
                        "date": "2026-12-25T10:00:00Z",
                    },
                    {
                        "account_id": "a2",
                        "account_label": "OK.de",
                        "provider": "ok_de",
                        "uid": "22",
                        "subject": "Order shipped",
                        "sender": "shop@example.org",
                        "date": "2026-12-24T09:00:00Z",
                        "snippet": "Tracking ready",
                    },
                ]
            },
        ]
    )
    docs = await async_fetch_mail_hub_documents(hass, limit=10)
    assert len(docs) == 2
    assert docs[0]["uid"] == "10"
    assert docs[0]["source"] == "mail_hub"
    assert docs[0]["amount_hint"] == "49,99 EUR"
    assert docs[1]["uid"] == "22"
    assert docs[1]["category"] == "orders"
