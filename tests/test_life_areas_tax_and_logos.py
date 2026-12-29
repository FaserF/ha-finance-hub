"""Wave 2 tests: life areas, tax list, merchant logos, everyday suggestions, FinTS bank errors, HA alerts."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

from custom_components.finance_hub.binary_sensor import (
    FinanceHubCancellationDueBinarySensor,
)
from custom_components.finance_hub.client_sync import extract_fints_bank_messages
from custom_components.finance_hub.hub_hygiene import dispatch_cancellation_events
from custom_components.finance_hub.life_areas_tax import (
    compute_life_areas,
    compute_tax_summary,
)
from custom_components.finance_hub.merchant_logos import (
    build_logo_url,
    resolve_merchant_domain,
    suggest_everyday_category,
)


def test_life_areas_average_sublet_offset_and_presets() -> None:
    txs = [
        {"id": "m1", "date": "2026-10-01", "amount": -1000.0, "applicant_name": "Vermieter", "category": "Housing"},
        {"id": "m2", "date": "2026-11-01", "amount": -1000.0, "applicant_name": "Vermieter", "category": "Housing"},
        {"id": "sub", "date": "2026-11-05", "amount": 200.0, "applicant_name": "Untermieter", "category": "Housing"},
    ]
    contracts = [{"merchant_key": "vermieter", "name": "Vermieter", "category": "Housing", "effective_monthly_cost": 1000.0, "is_active": True, "status": "confirmed"}]
    areas_cfg = [{"id": "a1", "name": "Home", "emoji": "🏡", "categories": ["Housing"], "contract_keys": ["vermieter"]}]
    res = compute_life_areas(txs, contracts, areas_cfg, months=2, today=date(2026, 12, 10))
    assert len(res["areas"]) == 1
    # (1000 + 800) / 2 = 900
    assert res["areas"][0]["monthly_avg"] == 900.0
    assert res["areas"][0]["fixed_monthly"] == 1000.0
    assert any(p["name"] == "Wohnung" for p in res["presets"])


def test_tax_summary_groups_and_override() -> None:
    txs = [
        {"id": "d1", "date": "2026-03-01", "amount": -50.0, "applicant_name": "Wikimedia Deutschland", "category": "Donations"},
        {"id": "d2", "date": "2026-04-01", "amount": -30.0, "applicant_name": "Excluded Spende", "category": "Donations"},
        {"id": "f1", "date": "2026-05-01", "amount": 420.0, "applicant_name": "Finanzamt Mitte", "category": "Other Income"},
    ]
    res = compute_tax_summary(txs, [], {"d2": "exclude"}, years=[2026], today=date(2026, 12, 10))
    assert res["by_year"]["2026"]["donations"]["total"] == 50.0
    assert res["by_year"]["2026"]["tax_payments"]["total"] == 420.0


def test_merchant_logos_and_everyday_category_suggestions() -> None:
    assert resolve_merchant_domain("Spotify AB") == "spotify.com"
    assert build_logo_url("Spotify AB", enabled=True) == "/api/finance_hub/logo/spotify.com"
    assert build_logo_url("Spotify AB", enabled=False) is None
    assert suggest_everyday_category("Kaffee beim Bäcker") == "Groceries"
    assert suggest_everyday_category("Zahnarzt Kontrolle") == "Health"
    assert suggest_everyday_category("Gehalt Dezember", "income") == "Salary"


def test_fints_bank_error_extraction_redacts_iban() -> None:
    seg = SimpleNamespace(
        responses=[
            SimpleNamespace(code="9010", text="Zugriff verweigert für DE89370400440532013000")
        ]
    )
    fake_err = SimpleNamespace(
        find_segments=lambda name: [seg] if name == "HIRMG" else []
    )
    msg = extract_fints_bank_messages(fake_err)
    assert "[9010]" in msg
    assert "DE89370400440532013000" not in msg
    assert "[IBAN]" in msg


def test_cancellation_binary_sensor_and_event_dedup() -> None:
    contracts = [
        {"merchant_key": "gym", "name": "McFit", "cancellation_reminder_level": "7d", "last_cancellation_date": "2026-12-17", "days_until_cancellation": 7}
    ]
    coord = SimpleNamespace(data={"contracts_lifecycle": contracts}, last_update_success=True)
    entry = SimpleNamespace(entry_id="hub1", title="Hub", data={"connection_type": "hub"})
    bs = FinanceHubCancellationDueBinarySensor(coord, entry, "2.2.2")
    assert bs.is_on is True
    assert bs.extra_state_attributes["days_until_deadline"] == 7

    hass = SimpleNamespace(bus=MagicMock())
    sent: set[tuple[str, str]] = set()
    first = dispatch_cancellation_events(hass, contracts, sent)
    second = dispatch_cancellation_events(hass, contracts, sent)
    assert len(first) == 1
    assert len(second) == 0
    hass.bus.async_fire.assert_called_once()
