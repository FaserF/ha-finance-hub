# Providers & Connections

Finance & Banking Hub aggregates multiple providers into one deduplicated portfolio and cashflow model.

## Banking

- **FinTS 3.0 (HBCI):** German banks via BLZ/HTTPS endpoint, login, PIN, and optional TAN medium. Plaintext `http://` URLs are rejected.
- **Enable Banking (PSD2 / Open Banking):** European banks, PayPal, and Klarna via RSA private key (`.pem`), Application ID, country code, and OAuth callback. Use `https://` redirect URLs (or `http://localhost` for local callbacks).

## Brokers & Portfolio

- **Trade Republic:** Direct read-only WebSocket login (phone + PIN + 2FA/App Push) or companion add-on host/port. Session tokens refresh automatically; expired sessions create a repair issue and trigger re-auth.
- **Trading 212:** Read-only portfolio + dividend sync, plus optional gated order services (`place_market_order`, `place_limit_order`, `cancel_order`, `cancel_all_orders`).
- **Alpaca Markets:** Live or paper trading accounts with read sync and optional gated order/position actions.
- **Finanzfluss Copilot:** Account/portfolio sync with OTP support plus Informer ETF/stock metadata lookup (TER, top holdings, countries, sectors, regions, currencies).

## Supplemental Sources

- **MoneyManager PC Manager:** Sync accounts, categories, recurring rules, and TSV exports from the local MoneyManager server.
- **Yahoo Finance:** Market overview, ticker search, quotes, historical OHLCV data, and configurable watchlist sensors.
- **Manual Accounts:** Track cash, loans, real estate, or unsupported banks via the **More** tab or `finance_hub.upsert_manual_account`.

## Known Limitations

- Bank TAN/PSD2 consents expire periodically per PSD2 regulation (usually every 90–180 days) and require re-authorization.
- Yahoo Finance and Finanzfluss Informer rely on public web endpoints and may throttle high request rates.
- Read-only brokers (Trade Republic) never expose order placement APIs.
