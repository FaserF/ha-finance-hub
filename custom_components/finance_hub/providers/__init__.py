"""Unified native provider modules for Finance & Banking Hub."""

from __future__ import annotations

CONNECTION_TYPE_TRADING212 = "native_trading212"
CONNECTION_TYPE_ALPACA = "native_alpaca"
CONNECTION_TYPE_FINANZFLUSS = "native_finanzfluss"
CONNECTION_TYPE_MONEYMANAGER = "native_moneymanager"

__all__ = [
    "CONNECTION_TYPE_ALPACA",
    "CONNECTION_TYPE_FINANZFLUSS",
    "CONNECTION_TYPE_MONEYMANAGER",
    "CONNECTION_TYPE_TRADING212",
]
