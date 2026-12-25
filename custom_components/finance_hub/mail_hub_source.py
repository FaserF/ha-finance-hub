"""Optional Mail Hub data source discovering invoices and orders from emails."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

MAIL_HUB_DOMAIN = "mail_hub"
MAIL_HUB_SEARCH_SERVICE = "search_messages"
DEFAULT_MAIL_HUB_PRESETS = ("invoices", "orders")
DEFAULT_MAIL_HUB_SINCE_DAYS = 30
DEFAULT_MAIL_HUB_LIMIT = 50


def is_mail_hub_available(hass: HomeAssistant) -> bool:
    """Return True if the Mail Hub search_messages service is registered."""
    return bool(hass.services.has_service(MAIL_HUB_DOMAIN, MAIL_HUB_SEARCH_SERVICE))


async def async_fetch_mail_hub_documents(
    hass: HomeAssistant,
    *,
    presets: tuple[str, ...] = DEFAULT_MAIL_HUB_PRESETS,
    since_days: int = DEFAULT_MAIL_HUB_SINCE_DAYS,
    limit: int = DEFAULT_MAIL_HUB_LIMIT,
) -> list[dict[str, Any]]:
    """Fetch and deduplicate invoice/order emails from Mail Hub.

    Returns an empty list cleanly when ``mail_hub`` is not installed or unavailable.
    """
    if not is_mail_hub_available(hass):
        return []

    seen: set[tuple[str, str]] = set()
    documents: list[dict[str, Any]] = []

    for preset in presets:
        try:
            response = await hass.services.async_call(
                MAIL_HUB_DOMAIN,
                MAIL_HUB_SEARCH_SERVICE,
                {
                    "preset": preset,
                    "since_days": max(int(since_days), 1),
                    "limit": max(int(limit), 1),
                },
                blocking=True,
                return_response=True,
            )
        except Exception as err:
            _LOGGER.warning("Mail Hub %s search failed: %s", preset, err)
            continue

        messages = (
            response.get("messages")
            if isinstance(response, dict)
            and isinstance(response.get("messages"), list)
            else []
        )
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            account_id = str(msg.get("account_id") or "")
            uid = str(msg.get("uid") or "")
            dedup_key = (account_id, uid)
            if not uid or dedup_key in seen:
                continue
            seen.add(dedup_key)
            documents.append(
                {
                    "source": MAIL_HUB_DOMAIN,
                    "account_id": account_id,
                    "account_label": str(msg.get("account_label") or ""),
                    "provider": str(msg.get("provider") or ""),
                    "uid": uid,
                    "category": preset,
                    "subject": str(msg.get("subject") or ""),
                    "sender": str(msg.get("sender") or ""),
                    "date": str(msg.get("date") or ""),
                    "snippet": str(msg.get("snippet") or ""),
                    "amount_hint": msg.get("amount_hint"),
                    "order_hint": msg.get("order_hint"),
                }
            )

    documents.sort(key=lambda item: item.get("date") or "", reverse=True)
    return documents[: max(int(limit), 1)]
