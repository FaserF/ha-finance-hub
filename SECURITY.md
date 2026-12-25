# Security & Privacy Assessment (`FaserF/ha-finance-hub` / `finance_hub`)

This document provides a **transparent, factual overview** of how `finance_hub` (`FaserF/ha-finance-hub`) handles financial credentials, personal data, external network connections, and Home Assistant permissions — including architectural limitations and security concerns you should understand before connecting real banking or brokerage accounts.

Nothing in this document is exaggerated or omitted.

---

## 1. Credential & Financial Data Storage (Important Reality Check)

Home Assistant **does not encrypt `.storage/` files at rest**.

- **Config entries (`.storage/core.config_entries`)**: Stored as **unencrypted plaintext JSON** on the Home Assistant host filesystem (and inside unencrypted Home Assistant backups). Depending on which providers you configure, this file contains:
  - **FinTS 3.0 / HBCI**: Bank code (BLZ), FinTS server URL, online banking login/username, and **online banking PIN**.
  - **PSD2 / Open Banking (Enable Banking)**: Application ID, **unencrypted RSA private key (PEM)**, and PSD2 `session_id`.
  - **Trade Republic (Native)**: Phone number, PIN, `session_token`, and `refresh_token`.
  - **Trading 212**: API key and API secret.
  - **Alpaca Markets**: API key ID and secret key.
  - **Finanzfluss Copilot**: Email, password (if stored), and session/refresh tokens.
  - **MoneyManager (Local)**: Local server host/port, optional passcode, and supplemental cached snapshot in `.storage/finance_hub_mm_<entry_id>`.
  - **Paperless-ngx (optional)**: API URL and token passed via service calls (`sync_paperless`) for invoice matching and reconciliation.
  - **MCP Server (opt-in)**: When `mcp_enabled` is enabled, a dedicated bearer API token (`mcp_api_token`) is stored in config entry options.
  - **MariaDB Sync (optional)**: Database hostname, username, and password.
- **Persistent history & caches**:
  - `.storage/finance_hub.history_portfolio_hub` stores deduplicated transaction histories (dates, amounts, counterparty names, remittance purposes, account IDs), daily net-worth snapshots, manual accounts (including IBANs), budgets, and category rules in **plaintext JSON**.
  - `.storage/finance_hub.psd2_cache.<entry_id>` caches PSD2 account balances and recent transactions in **plaintext JSON**.
  - `.storage/finance_hub.xray_cache` caches ETF/security metadata (ISINs, regions, sectors) in **plaintext JSON**.
  - `.storage/finance_hub_grocery_receipts` stores ingested supermarket receipt payloads (store, date, total, itemized line items) in **plaintext JSON** for bank-booking reconciliation.
- **Home Assistant Recorder & Optional MariaDB**:
  - Entity states and attributes (account balances, depot holdings, last transaction counterparty/purpose, net worth) are recorded in plaintext in Home Assistant's Recorder database (`home-assistant_v2.db`).
  - If optional MariaDB sync is enabled, snapshots, positions, transactions, manual accounts, budgets, and rules are written in plaintext to the configured MariaDB database. The `pymysql` connection does **not** enforce TLS by default (intended only for local/container networks such as `core-mariadb`).

> [!WARNING]
> Anyone with shell/root access to your Home Assistant host, access to your `.storage/` directory, or access to an unencrypted Home Assistant backup can read all stored banking/broker credentials and financial histories.

---

## 2. Outbound Network Connections & Third-Party Data Flows

The integration does **not** have a single "zero third-party" mode across all features. Below is every outbound network connection the integration can make:

| Feature / Provider | Destination | Protocol | Data Sent | Third-Party Intermediary? |
| :--- | :--- | :--- | :--- | :--- |
| **FinTS 3.0 / HBCI** | Your bank's official FinTS endpoint (`https://...` enforced) | HTTPS | BLZ, login, PIN, FinTS queries | **No** (direct HA → Bank) |
| **FinTS Bank Directory** | `github.com/aqbanking/aqbanking/.../de.tar.bz2` | HTTPS | None (public bank list download during setup, capped at 10 MB) | Public GitHub repo (AqBanking) |
| **PSD2 / Open Banking** | `https://api.enablebanking.com` | HTTPS + RS256 JWT (5 min TTL) | App ID, OAuth code, `session_id` | **Yes** — Enable Banking is a licensed PSD2 AIS intermediary |
| **Trade Republic (Native)** | `https://api.traderepublic.com` / `wss://api.traderepublic.com` | HTTPS / WSS | Phone number, PIN, 2FA code, session/refresh cookies | **No** (direct to unofficial TR web API) |
| **Trading 212** | `https://live.trading212.com` or `demo.trading212.com` | HTTPS (Basic Auth) | API key & secret | **No** (direct HA → Trading 212) |
| **Alpaca Markets** | `https://paper-api.alpaca.markets` or `api.alpaca.markets` | HTTPS | API key ID & secret key | **No** (direct HA → Alpaca) |
| **Finanzfluss Copilot** | `https://hippoverse.finanzfluss.de/api` | HTTPS | Email, password, OTP, Bearer tokens *(note: upstream refresh endpoint takes `refresh_token` as a URL query parameter)* | **Yes** (Finanzfluss service) |
| **ECB Inflation & Deposit Rate** | `https://data-api.ecb.europa.eu` | HTTPS | None (public Germany HICP & ECB Deposit Facility Rate, cached 7 days) | Public ECB API (no personal data) |
| **Portfolio X-Ray & Informer (opt-in)** | `https://www.justetf.com/en/etf-profile.html?isin=<ISIN>` & `https://www.finanzfluss.de/informer/...` | HTTPS | **Queried security ISINs / search terms only** (no quantities, no balances, no identity; cached 7 days) | **Yes** — JustETF / Finanzfluss Informer see queried ISINs |
| **Yahoo Finance** | `https://query1.finance.yahoo.com` / `https://query2.finance.yahoo.com` | HTTPS | Ticker symbols, ISINs, or search queries only (no balances, quantities, or identity) | **Yes** — Yahoo Finance sees queried tickers/ISINs |
| **Paperless-ngx (opt-in)** | Configured Paperless host (`http(s)://<host>/api/...`) | HTTP / HTTPS | API token; fetches document metadata and OCR text for invoice reconciliation | **No** (self-hosted / user-configured instance) |
| **MoneyManager (Local)** | Configured local LAN/host (`http(s)://<host>:<port>`) | HTTP / HTTPS | Optional passcode, read-only local PC Manager sync | **No** (100% local LAN/host) |

---

## 3. Access Scope: Read-Only vs. Write / Order Execution

- **Strictly Read-Only Providers**:
  - **FinTS 3.0 / HBCI**: Only invokes read operations (`get_sepa_accounts`, `get_balance`, `get_transactions`, `get_holdings`, `get_statements`, `get_scheduled_debits`). It never constructs or submits payment/transfer segments.
  - **Enable Banking (PSD2)**: Uses read-only Account Information Service (AIS) OAuth2 consents (valid 90–180 days). It cannot initiate payments.
  - **Trade Republic (Native)**, **Finanzfluss**, & **MoneyManager**: Read-only portfolio/cash/timeline queries.
  - **100% Local Analytics (No External AI / Cloud Telemetry)**: Kennzahlen, ETF Look-Through Breakdown, Benchmark comparisons, Dividend/Interest Calendar, Wealth Simulation, Financial Goals, and Real Estate tracking are computed deterministically inside your Home Assistant instance.
  - **Home Assistant LLM API (`llm_api.py`)**: Exposes only two read-only aggregate tools (`fints_get_net_worth`, `fints_get_cashflow_summary`) with no individual account numbers, transactions, or credentials.
  - **Grocery Receipt Ingestion (`ingest_receipt`)**: Accepts local service payloads (store, date, total, optional line items), reconciles them against existing transactions, and stores metadata locally without outbound calls.
- **Write / Order-Capable Providers**:
  - **Alpaca Markets**: Exposes `alpaca_place_order`, `alpaca_cancel_order`, and `alpaca_close_position` services. Targets Paper Trading by default; live trading requires explicitly passing `confirm_live: true`.
  - **Trading 212**: Exposes `trading212_get_orders`, `trading212_get_dividends`, `trading212_place_market_order`, `trading212_place_limit_order`, `trading212_cancel_order`, and `trading212_cancel_all_orders` services. Live account order placement and cancellation require explicitly passing `confirm_live: true`.
- **Opt-In Streamable HTTP MCP Server (`/api/finance_hub/mcp`)**:
  - **Disabled by default** (`mcp_enabled: false`). When enabled, registers `/api/finance_hub/mcp` with Home Assistant `requires_auth = False` and enforces its own bearer API token guard (`mcp_api_token` via `Authorization: Bearer <token>` or legacy `?token=<token>`).
  - Exposes tools for net worth, accounts, portfolio holdings, X-Ray, dividends, transactions, cashflow, recurring payments, AI insights, sync, manual account upsert, Yahoo Finance market data (`yahoo_*`), and Trading 212 order tools (`finance_t212_place_market_order`, `finance_t212_place_limit_order`, `finance_t212_cancel_order`).
  - Setting `mcp_read_only: true` blocks all mutating tools. Trading 212 order placement and cancellation via MCP are **additionally gated** behind `mcp_allow_trading: true` **and** `confirm_live: true` for live accounts.
- **Home Assistant Supervisor API**:
  - `traderepublic_migration.py` reads `SUPERVISOR_TOKEN` to detect and optionally stop legacy Trade Republic add-ons when migration is triggered.

---

## 4. Known Security & Privacy Concerns

1. **FinTS PIN Blast Radius**:
   - Unlike PSD2 OAuth2 (which issues time-limited, read-only tokens without storing your PIN), FinTS 3.0 requires storing your online banking PIN in Home Assistant. If your Home Assistant host is compromised, an attacker obtains your FinTS login and PIN. Financial transfers remain protected by your bank's mandatory PSD2 Strong Customer Authentication (2FA/TAN), and many banks allow creating a **read-only sub-user** for FinTS.
2. **Home Assistant Multi-User Visibility**:
   - Home Assistant's state machine and embedded sidebar panel (`require_admin=False` for viewing) expose entity states/attributes (balances, depot holdings, last transaction purpose/counterparty, net worth) to **all authenticated Home Assistant users**, not only admins. Mutating WebSocket actions (Trade Republic login/tokens, budgets, manual accounts, CSV import) require Home Assistant **Admin** privileges (`@websocket_api.require_admin`).
3. **Unofficial Broker APIs**:
   - Native Trade Republic and Finanzfluss integrations communicate with unofficial web APIs. Upstream API changes, anti-bot rate limits, or account security reviews can occur at any time.
4. **ISIN Metadata Leakage (Portfolio X-Ray)**:
   - When the optional Portfolio X-Ray sensors are enabled, your Home Assistant instance queries `justetf.com` with each held ISIN. If you do not want an external site to see which ETFs/securities you hold from your IP address, keep the X-Ray sensors disabled.
5. **MCP Server Exposure & Token Hygiene**:
   - Enabling `/api/finance_hub/mcp` grants token holders access to account balances, transactions, and (unless `mcp_read_only: true`) sync/manual-account writes. If `mcp_allow_trading: true` is also enabled, a leaked MCP token can place or cancel Trading 212 orders (still requiring `confirm_live: true` on live accounts). Always prefer `Authorization: Bearer <token>` over `?token=<token>` to avoid leaking tokens in reverse-proxy access logs.
6. **Upstream Python Dependencies**:
   - Relies on `fints`, `mt-940`, `pymysql`, `PyJWT`, `cryptography`, and `websockets`. Keep Home Assistant and the integration updated to receive upstream security patches.

---

## 5. Implemented Security Controls

The following controls are enforced in code:

- **HTTPS Enforcement**: FinTS server URLs must use `https://`; Enable Banking redirect URLs must use `https://` (or `http://localhost` / `127.0.0.1`).
- **OAuth2 CSRF Protection**: Enable Banking setup and repair flows generate a cryptographic `state` token (`secrets.token_urlsafe(24)`) and verify callback `state` using constant-time `hmac.compare_digest()`.
- **Short-Lived JWTs**: Enable Banking RS256 JWTs are minted per request with a **5-minute (`300s`) TTL**.
- **No Credential Echo to Browser**: Repair and Options flows never send stored banking PINs or MariaDB passwords back to the frontend as form defaults.
- **Diagnostics & Log Redaction**: `mask_sensitive_data()` recursively scrubs PINs, passwords, MariaDB passwords, Enable Banking private keys/sessions, Trade Republic phone/tokens, Trading 212/Alpaca API keys/secrets, Finanzfluss credentials, logins, owner names, and transaction purposes from diagnostics. IBANs and account numbers are masked (`DE89 **** **** **** **12 34`) in entity attributes, device names, and logs.
- **Path-Traversal & DoS Guards**: `import_transactions` validates `file_path` against Home Assistant's `allowlist_external_dirs` (`hass.config.is_allowed_path()`) and caps file size at 10 MB; AqBanking archive reads are capped at 10 MB; custom category regex rules are guarded against ReDoS; X-Ray ISINs are validated against strict ISO-6166 format (`^[A-Z]{2}[A-Z0-9]{9}[0-9]$`).
- **Live Trading Safety Guards**: Alpaca order placement/cancellation/closing and Trading 212 order placement/cancellation require `confirm_live: true` on live accounts. Via MCP, Trading 212 order tools additionally require `mcp_enabled: true`, `mcp_read_only: false`, and `mcp_allow_trading: true`.
- **Native Embedded UI Only**: The legacy standalone PHP/Nginx `web_ui/` was removed to eliminate external web-server authentication, CSRF, and XSS attack surfaces. The Finance Copilot panel runs natively inside Home Assistant's authenticated frontend and Shadow DOM.

---

## 6. Recommended User Hardening Practices

1. **Prefer PSD2 (Enable Banking) or Read-Only FinTS Sub-Users**: If your bank supports PSD2 via Enable Banking or offers a read-only FinTS sub-user (e.g., Sparkasse, Volksbank), prefer that over storing your primary full-access banking PIN.
2. **Enable Encrypted Home Assistant Backups & Full-Disk Encryption**: Never store unencrypted Home Assistant backups in untrusted cloud storage.
3. **Restrict Home Assistant Access**: Use strong unique passwords + 2FA (MFA) for all Home Assistant accounts, and do not grant HA access to untrusted users if you display personal finances on dashboards.
4. **Use Least-Privilege API Keys**: For Trading 212 and Alpaca, disable order-execution permissions on your API key if you only want read-only portfolio tracking.
5. **Respect Bank Polling Limits**: Keep FinTS polling $\ge$ 30 minutes (default 4 hours) and PSD2 polling $\ge$ 6 hours to avoid triggering bank fraud lockouts.
6. **Disable X-Ray if ISIN Privacy Matters**: Keep the optional Portfolio X-Ray sensors disabled if you do not want ISINs queried against `justetf.com`.

---

## 7. Reporting a Vulnerability

If you discover a security vulnerability in this integration:

1. **Do NOT open a public GitHub issue.**
2. Report it privately via [GitHub Security Advisories](https://github.com/FaserF/ha-finance-hub/security/advisories/new) or email `github@fabiseitz.de`.
3. Include reproduction steps, affected component, and impact.
4. We aim to acknowledge reports within 48 hours and release fixes promptly.
