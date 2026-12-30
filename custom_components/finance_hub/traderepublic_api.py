"""Strictly Read-Only Python client for Trade Republic API using WebSockets.

This client only supports fetching portfolio, cash, exemption orders, and savings plans.
WARNING: Under no circumstances should buy, sell, or order execution methods be added.
"""

from __future__ import annotations

import asyncio
import json
import logging
import ssl
from typing import Any

import websockets

from .traderepublic_parsers import (
    apply_cash_payload,
    build_tr_holding,
    parse_ticker_quote,
    parse_timeline_items,
)

_LOGGER = logging.getLogger(__name__)


class TradeRepublicAPIError(Exception):
    """Base exception for Trade Republic API."""


class CannotConnectError(TradeRepublicAPIError):
    """Error indicating connection failure."""


class InvalidAuthError(TradeRepublicAPIError):
    """Error indicating invalid credentials."""


class OTPRequiredError(TradeRepublicAPIError):
    """Error indicating OTP or Push confirmation is required."""


class TradeRepublicAPIClient:
    """Read-Only client for interacting with Trade Republic's WebSocket API."""

    def __init__(
        self,
        phone_number: str,
        pin: str,
        session_token: str | None = None,
        *,
        device_id: str | None = None,
    ) -> None:
        """Initialize the client."""
        self.phone_number = phone_number
        self.pin = pin
        self.session_token = session_token
        self.device_id = (device_id or "").strip() or None
        self.ws: Any = None
        self._msg_id = 1

    async def connect(self) -> None:
        """Establish WebSocket connection."""
        try:
            from .traderepublic_auth import TR_USER_AGENT

            loop = asyncio.get_running_loop()
            ssl_context = await loop.run_in_executor(None, ssl.create_default_context)
            headers = {
                "User-Agent": TR_USER_AGENT,
                "Origin": "https://app.traderepublic.com",
            }
            clean_token = None
            if self.session_token:
                clean_token = self.session_token.strip().strip('"').strip("'")
                if clean_token.lower().startswith("bearer "):
                    clean_token = clean_token[7:].strip()
                headers["Cookie"] = (
                    f"tr_session={clean_token}; tr_session_id={clean_token}; sessionToken={clean_token}"
                )

            try:
                self.ws = await websockets.connect(
                    "wss://api.traderepublic.com",
                    ssl=ssl_context,
                    additional_headers=headers,
                )
            except Exception as first_exc:
                # If cookies-only upgrade rejected, try with Authorization Bearer header
                if clean_token and (
                    "401" in str(first_exc)
                    or getattr(first_exc, "status_code", None) == 401
                ):
                    auth_headers = {
                        "User-Agent": headers["User-Agent"],
                        "Origin": headers["Origin"],
                        "Authorization": f"Bearer {clean_token}",
                        "Cookie": headers.get("Cookie", ""),
                    }
                    try:
                        self.ws = await websockets.connect(
                            "wss://api.traderepublic.com",
                            ssl=ssl_context,
                            additional_headers=auth_headers,
                        )
                    except Exception:  # noqa: BLE001
                        raise first_exc from None
                else:
                    raise

            # Handshake
            handshake_payload: dict[str, Any] = {
                "locale": "de",
                "platformId": "web",
                "appVersion": "4.120.0",
                "osVersion": "10.0.0",
            }

            if self.session_token:
                handshake_payload["token"] = clean_token
            await self._send("connect 26 " + json.dumps(handshake_payload))
            resp = await self._recv()
            if not resp or "connected" not in resp:
                if resp and (
                    "401" in resp
                    or "unauth" in resp.lower()
                    or "no auth token" in resp.lower()
                    or "error" in resp.lower()
                    or "invalid" in resp.lower()
                ):
                    raise InvalidAuthError(
                        f"Session token expired or invalid (handshake: {resp})"
                    )
                raise CannotConnectError("Handshake failed")
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if "429" in str(exc) or status_code == 429:
                _LOGGER.warning(
                    "Trade Republic WebSocket rate-limited (HTTP 429): %s", exc
                )
                raise CannotConnectError(
                    f"Trade Republic WebSocket rate-limited (HTTP 429): {exc}"
                ) from exc
            if "401" in str(exc) or status_code == 401:
                _LOGGER.debug(
                    "Trade Republic session token expired (HTTP 401): %s", exc
                )
                raise InvalidAuthError(
                    f"Session token expired or invalid (HTTP 401): {exc}"
                ) from exc
            _LOGGER.error("Failed to connect to Trade Republic WebSocket: %s", exc)
            raise CannotConnectError(f"WebSocket connection failed: {exc}") from exc

    async def verify_session(self) -> bool:
        """Verify if the session token is valid."""
        import time

        if not self.session_token:
            _LOGGER.debug("verify_session skipped: no session token available")
            return False
        try:
            sub_id = self._msg_id
            await self._send(
                f"sub {sub_id} " + json.dumps({"type": "compactPortfolioByType"})
            )
            self._msg_id += 1

            start_time = time.time()
            while time.time() - start_time < 4.0:
                resp = await self._recv()
                if not resp:
                    continue
                parts = resp.split(" ", 2)
                if len(parts) >= 3:
                    sub_id_str, status, payload_str = parts
                    if sub_id_str == str(sub_id):
                        if status == "A":
                            return True
                        if status == "E":
                            _LOGGER.warning(
                                "verify_session rejected token: %s", payload_str
                            )
                            return False
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Login check failed: %s", err)
        return False

    async def fetch_portfolio_data(
        self,
        interest_rate: float | None = None,
        *,
        include_positions: bool = True,
        include_timeline: bool = True,
    ) -> dict[str, Any]:
        """Fetch read-only portfolio metrics, cash balance, and savings plans."""
        import time

        if not self.session_token:
            raise InvalidAuthError("Session token missing, authenticate first")

        results: dict[str, Any] = {
            "net_value": 0.0,
            "available_cash": 0.0,
            "invested_capital": 0.0,
            "savings_plans_count": 0,
            "holdings": [],
            "card_status": "INACTIVE",
            "card_saveback_earned": 0.0,
            "card_saveback_limit": 0.0,
            "recent_transactions": [],
        }
        portfolio_payload: dict[str, Any] = {}
        prices: dict[str, float] = {}
        prev_closes: dict[str, float] = {}
        ticker_subs: dict[int, dict[str, Any]] = {}

        try:
            # Sub to compactPortfolioByType
            await self._send(
                f"sub {self._msg_id} " + json.dumps({"type": "compactPortfolioByType"})
            )
            sub_portfolio_id = self._msg_id
            self._msg_id += 1

            # Sub to cash
            await self._send(f"sub {self._msg_id} " + json.dumps({"type": "cash"}))
            sub_cash_id = self._msg_id
            self._msg_id += 1

            # Sub to savingsPlans
            await self._send(
                f"sub {self._msg_id} " + json.dumps({"type": "savingsPlans"})
            )
            sub_savings_id = self._msg_id
            self._msg_id += 1

            # Sub to card
            await self._send(f"sub {self._msg_id} " + json.dumps({"type": "card"}))
            sub_card_id = self._msg_id
            self._msg_id += 1

            # Sub to timeline
            await self._send(f"sub {self._msg_id} " + json.dumps({"type": "timelineTransactions"}))
            sub_timeline_id = self._msg_id
            self._msg_id += 1

            # Phase 1: Read initial portfolio, cash, card, and timeline data
            start_time = time.time()
            has_portfolio = False
            has_cash = False
            has_savings = False
            has_card = False
            has_timeline = False
            while time.time() - start_time < 5.0:
                if (
                    has_portfolio
                    and has_cash
                    and has_savings
                    and has_card
                    and has_timeline
                ):
                    break
                msg = await self._recv()
                if not msg:
                    continue
                parts = msg.split(" ", 2)
                if len(parts) >= 3:
                    sub_id_str, status, payload_str = parts
                    if status == "A":
                        try:
                            sub_id = int(sub_id_str)
                            payload = json.loads(payload_str)
                            if sub_id == sub_portfolio_id:
                                portfolio_payload = payload
                                has_portfolio = True
                            elif sub_id == sub_cash_id:
                                apply_cash_payload(results, payload)
                                has_cash = True
                            elif sub_id == sub_savings_id:
                                results["savings_plans_count"] = len(
                                    payload.get("savingsPlans") or []
                                )
                                has_savings = True
                            elif sub_id == sub_card_id:
                                results["card_status"] = payload.get(
                                    "status", "INACTIVE"
                                )
                                results["card_saveback_earned"] = float(
                                    payload.get("savebackEarned") or 0.0
                                )
                                results["card_saveback_limit"] = float(
                                    payload.get("savebackLimit") or 0.0
                                )
                                has_card = True
                            elif sub_id == sub_timeline_id:
                                results["recent_transactions"] = parse_timeline_items(
                                    payload
                                )
                                has_timeline = True
                        except (ValueError, KeyError, TypeError):
                            continue
                    elif status == "E":
                        try:
                            sub_id = int(sub_id_str)
                            if sub_id in (sub_portfolio_id, sub_cash_id):
                                _LOGGER.error(
                                    "Trade Republic core subscription %s failed: %s",
                                    sub_id_str,
                                    payload_str,
                                )
                                raise InvalidAuthError(
                                    f"Session token expired or invalid (subscription error): {payload_str}"
                                )
                            elif sub_id == sub_card_id:
                                has_card = True
                            elif sub_id == sub_timeline_id:
                                has_timeline = True
                            elif sub_id == sub_savings_id:
                                has_savings = True
                        except ValueError:
                            _LOGGER.debug(
                                "Ignoring non-integer subscription error id: %s",
                                sub_id_str,
                            )

            if not has_portfolio and not has_cash:
                _LOGGER.error("No portfolio or cash data received from Trade Republic")
                raise InvalidAuthError(
                    "Session token expired or invalid (no portfolio/cash data received)"
                )

            # Parse positions and subscribe to tickers
            positions = [
                pos
                for cat in portfolio_payload.get("categories", [])
                for pos in cat.get("positions", [])
            ]

            if positions:
                for pos in positions:
                    isin = pos.get("isin")
                    if isin:
                        ex_ids = pos.get("exchangeIds")
                        is_crypto = pos.get(
                            "instrumentType"
                        ) == "crypto" or isin.startswith("XF")
                        default_ex = "BHS" if is_crypto else "LSX"
                        ex_suffix = (
                            ex_ids[0]
                            if isinstance(ex_ids, list) and ex_ids
                            else default_ex
                        )
                        ticker_id = f"{isin}.{ex_suffix}"
                        await self._send(
                            f"sub {self._msg_id} "
                            + json.dumps({"type": "ticker", "id": ticker_id})
                        )
                        ticker_subs[self._msg_id] = pos
                        self._msg_id += 1

                # Phase 2: Read ticker prices
                start_time = time.time()
                while time.time() - start_time < 3.0 and len(prices) < len(positions):
                    msg = await self._recv()
                    if not msg:
                        continue
                    parts = msg.split(" ", 2)
                    if len(parts) >= 3:
                        sub_id_str, status, payload_str = parts
                        if status == "A":
                            try:
                                sub_id = int(sub_id_str)
                                payload = json.loads(payload_str)
                                if sub_id in ticker_subs:
                                    pos = ticker_subs[sub_id]
                                    px, prev_c = parse_ticker_quote(payload)
                                    if px is not None:
                                        prices[pos["isin"]] = px
                                    if prev_c is not None and prev_c > 0:
                                        prev_closes[pos["isin"]] = prev_c
                            except (ValueError, KeyError, TypeError, AttributeError):
                                continue

            # Phase 3: Calculate totals
            invested_capital = 0.0
            securities_value = 0.0
            holdings = []

            for pos in positions:
                isin = pos.get("isin")
                name = pos.get("name", isin)
                try:
                    net_size = float(pos.get("netSize", 0.0))
                    average_buy_in = float(pos.get("averageBuyIn", 0.0))
                except (ValueError, TypeError):
                    continue

                pos_invested = net_size * average_buy_in
                invested_capital += pos_invested

                raw_net_value = (
                    pos.get("netValue")
                    or pos.get("value")
                    or pos.get("marketValue")
                    or pos.get("currentValue")
                )
                raw_profit = (
                    pos.get("unrealisedProfit")
                    or pos.get("unrealisedPnl")
                    or pos.get("unrealizedProfit")
                    or pos.get("profit")
                )

                if raw_net_value is not None:
                    pos_value = float(raw_net_value)
                elif raw_profit is not None:
                    pos_value = pos_invested + float(raw_profit)
                else:
                    current_price = prices.get(isin, average_buy_in)
                    pos_value = net_size * current_price

                securities_value += pos_value

                holdings.append(
                    build_tr_holding(
                        pos,
                        isin=isin,
                        name=name,
                        net_size=net_size,
                        average_buy_in=average_buy_in,
                        pos_value=pos_value,
                        pos_invested=pos_invested,
                        prices=prices,
                        prev_closes=prev_closes,
                    )
                )

            results["invested_capital"] = invested_capital
            results["net_value"] = securities_value + results["available_cash"]
            results["total_profit"] = securities_value - invested_capital
            results["total_profit_percent"] = (
                (results["total_profit"] / invested_capital * 100)
                if invested_capital > 0
                else 0.0
            )
            results.setdefault("exemption_total", 1000.00)
            results.setdefault("exemption_used", 0.00)
            results["holdings"] = holdings

            # Interest/Tagesgeld Calculations (Priority: User override -> API rate -> 2.25 default)
            if interest_rate is not None:
                rate_factor = float(interest_rate) / 100.0
            elif results.get("api_interest_rate", 0) > 0:
                api_r = float(results["api_interest_rate"])
                rate_factor = api_r if api_r < 0.25 else api_r / 100.0
            else:
                rate_factor = 2.25 / 100.0
            results["interest_rate"] = round(rate_factor * 100.0, 4)
            results["accrued_interest_daily"] = results["available_cash"] * (
                rate_factor / 365.0
            )
            results["accrued_interest_monthly_est"] = results["available_cash"] * (
                rate_factor / 12.0
            )

            # Cleanup subscriptions
            await self._send(f"unsub {sub_portfolio_id}")
            await self._send(f"unsub {sub_cash_id}")
            await self._send(f"unsub {sub_savings_id}")
            await self._send(f"unsub {sub_card_id}")
            await self._send(f"unsub {sub_timeline_id}")
            for sub_id in ticker_subs:
                await self._send(f"unsub {sub_id}")

            return results
        except (InvalidAuthError, OTPRequiredError):
            raise
        except Exception as exc:
            _LOGGER.error("Failed to fetch Trade Republic portfolio data: %s", exc)
            raise TradeRepublicAPIError(f"Data fetch failed: {exc}") from exc

    async def close(self) -> None:
        """Close connection."""
        if self.ws:
            await self.ws.close()
            self.ws = None

    async def _send(self, message: str) -> None:
        """Helper to send message."""
        if self.ws:
            await self.ws.send(message)

    async def _recv(self) -> str | None:
        """Helper to receive message."""
        if self.ws:
            try:
                return await asyncio.wait_for(self.ws.recv(), timeout=10.0)
            except TimeoutError:
                return None
        return None
