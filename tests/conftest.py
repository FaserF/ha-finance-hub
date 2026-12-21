"""Pytest configuration and mocks for the FinTS Banking integration tests."""

from dataclasses import dataclass
from datetime import date
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.ha_test_mocks import (
    MockBinarySensorEntity,
    MockButtonEntity,
    MockConfigEntryAuthFailed,
    MockConfigFlow,
    MockCoordinatorEntity,
    MockDataUpdateCoordinator,
    MockEntity,
    MockEntityDescription,
    MockHomeAssistantError,
    MockOptionsFlow,
    MockSensorEntity,
    MockUpdateFailed,
    install_homeassistant_mocks,
    install_platform_stubs,
    mock_submodule,
)

install_platform_stubs()
install_homeassistant_mocks()

__all__ = [
    "MockBalance",
    "MockBalanceAmount",
    "MockBinarySensorEntity",
    "MockButtonEntity",
    "MockConfigEntryAuthFailed",
    "MockConfigFlow",
    "MockCoordinatorEntity",
    "MockDataUpdateCoordinator",
    "MockEntity",
    "MockEntityDescription",
    "MockHolding",
    "MockHomeAssistantError",
    "MockOptionsFlow",
    "MockSEPAAccount",
    "MockSensorEntity",
    "MockTransaction",
    "MockUpdateFailed",
    "mock_submodule",
]


@dataclass
class MockSEPAAccount:
    """Mock SEPA Account for tests."""

    iban: str = "DE89370501980000012345"
    bic: str = "COBADEFFXXX"
    accountnumber: str = "0000012345"
    subaccount: str = ""
    blz: str = "37050198"


@dataclass
class MockBalanceAmount:
    """Mock Amount for tests."""

    amount: float = 1250.75
    currency: str = "EUR"


@dataclass
class MockBalance:
    """Mock Balance for tests."""

    amount: Any = None
    date: Any = date(2026, 1, 15)
    status: str = "C"

    def __post_init__(self) -> None:
        if self.amount is None:
            self.amount = MockBalanceAmount()


@dataclass
class MockTransaction:
    """Mock Transaction for tests."""

    data: dict[str, Any]


@dataclass
class MockHolding:
    """Mock Holding for depot tests."""

    ISIN: str = "IE00B4L5Y983"
    name: str = "iShares Core MSCI World"
    pieces: float = 100.0
    market_value: float = 85.50
    total_value: float = 8550.0
    value_symbol: str = "EUR"
    valuation_date: Any = date(2026, 2, 1)
    acquisitionprice: float = 75.00


@pytest.fixture
def mock_hass() -> MagicMock:
    """Fixture providing a mocked Home Assistant instance."""
    hass = MagicMock()
    hass.data = {}
    hass.services = MagicMock()
    hass.services.has_service = MagicMock(return_value=False)
    hass.services.async_register = MagicMock()
    hass.services.async_remove = MagicMock()
    hass.config_entries = MagicMock()
    hass.config_entries.async_forward_entry_setups = AsyncMock(return_value=True)
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    hass.config_entries.async_reload = AsyncMock(return_value=True)
    hass.config_entries.async_update_entry = MagicMock()
    hass.config_entries.async_get_entry = MagicMock()

    async def async_add_executor_job(target, *args, **kwargs):
        return target(*args, **kwargs)

    hass.async_add_executor_job = AsyncMock(side_effect=async_add_executor_job)
    return hass


@pytest.fixture
def mock_config_entry() -> MagicMock:
    """Fixture providing a mock config entry."""
    entry = MagicMock()
    entry.entry_id = "test_entry_fints_123"
    entry.data = {
        "bank_code": "37050198",
        "login": "testuser",
        "pin": "secret123",
        "server": "https://fints.bank.de/fints",
        "customer_id": "testuser",
        "product_id": "9FA6681DEC0E304684CCAC800",
    }
    entry.options = {
        "scan_interval": 14400,
    }
    entry.async_on_unload = MagicMock()
    entry.add_update_listener = MagicMock()
    return entry


@pytest.fixture
def mock_fints_client() -> MagicMock:
    """Fixture providing a mocked raw FinTS3PinTanClient."""
    raw = MagicMock()
    raw.get_sepa_accounts.return_value = [
        MockSEPAAccount(
            iban="DE89370501980000012345",
            bic="COBADEFFXXX",
            accountnumber="0000012345",
            subaccount="",
            blz="37050198",
        ),
        MockSEPAAccount(
            iban="DE89370501980000099999",
            bic="COBADEFFXXX",
            accountnumber="0000099999",
            subaccount="01",
            blz="37050198",
        ),
    ]

    def mock_get_balance(acc):
        if acc.iban == "DE89370501980000012345":
            return MockBalance(
                amount=MockBalanceAmount(amount=2500.50, currency="EUR"),
                date=date(2026, 2, 1),
                status="C",
            )
        return MockBalance(
            amount=MockBalanceAmount(amount=500.00, currency="EUR"),
            date=date(2026, 2, 1),
            status="C",
        )

    raw.get_balance.side_effect = mock_get_balance

    raw.get_transactions.return_value = [
        MockTransaction(
            data={
                "amount": MockBalanceAmount(amount=-49.99, currency="EUR"),
                "date": "2026-02-01",
                "purpose": "Supermarket Groceries",
                "applicant_name": "REWE Market",
            }
        ),
        MockTransaction(
            data={
                "amount": MockBalanceAmount(amount=2000.00, currency="EUR"),
                "date": "2026-01-28",
                "purpose": "Monthly Salary",
                "applicant_name": "Acme Corp",
            }
        ),
    ]

    return raw
