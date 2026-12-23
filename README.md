<!-- readme:header-start -->
<!-- ha-marketplace:exclude-start -->
<p align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=03a9f4&height=200&section=header&text=Finance%20%26%20Banking%20Hub&fontSize=44&fontColor=ffffff&fontAlignY=40&desc=Unified%20Home%20Assistant%20Finance%20%26%20Banking%20Hub%20%28FinTS%203.0%2C%20PayPal%20%26%20Klarna%20via%20PSD2/Open...&descAlignY=68&descSize=18" alt="Finance & Banking Hub Banner" width="100%">
</p>
<!-- ha-marketplace:exclude-end -->

# Finance & Banking Hub

<!-- ha-marketplace:exclude-start -->
[![CI](https://github.com/FaserF/ha-finance-hub/actions/workflows/ci.yml/badge.svg)](https://github.com/FaserF/ha-finance-hub/actions/workflows/ci.yml)
[![Downloads (Current release)](https://img.shields.io/github/downloads/FaserF/ha-finance-hub/latest/finance_hub.zip?label=Downloads%20(Current%20release)&style=flat-square)](https://github.com/FaserF/ha-finance-hub/releases)
[![GitHub Release](https://img.shields.io/github/v/release/FaserF/ha-finance-hub?style=flat-square)](https://github.com/FaserF/ha-finance-hub/releases)
[![License](https://img.shields.io/github/license/FaserF/ha-finance-hub.svg?style=flat-square)](LICENSE)
[![Home Assistant Marketplace (fka HACS)](https://img.shields.io/badge/HA-Marketplace-blue.svg?style=flat-square)](https://my.home-assistant.io/redirect/marketplace_repository/?repository=FaserF/ha-finance-hub&category=integration)
[![Add to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=finance_hub)
[![Documentation](https://img.shields.io/badge/docs-Astro_Starlight-blue.svg?style=flat-square)](https://faserf.github.io/ha-finance-hub/)
<!-- ha-marketplace:exclude-end -->

Unified Home Assistant Finance & Banking Hub (FinTS 3.0, PayPal & Klarna via PSD2/Open Banking, Trade Republic, Trading 212, Alpaca Markets, Finanzfluss Copilot) with dynamic deduplication & Finance Copilot UI

## 🧭 Quick Links

| | | | |
| :--- | :--- | :--- | :--- |
| [📖 Docs](https://faserf.github.io/ha-finance-hub/) | [✨ Features](#-features) | [📦 Installation](#-installation) | [🐛 Issues](https://github.com/FaserF/ha-finance-hub/issues) |
| [🏠 All HA Projects](https://fabiseitz.de/ha) | [🤝 Contributing](#-contributing) | [❤️ Support](#-support-this-project) | [📄 License](#-license) |
<!-- readme:header-end -->

<!-- readme:docs-start -->
## 📖 Documentation & Guides

> Browse the interactive documentation UI at **[https://faserf.github.io/ha-finance-hub/](https://faserf.github.io/ha-finance-hub/)** — featuring full-text search, dark/light mode, configuration guides, and FAQ.

[🛡️ Security](https://faserf.github.io/ha-finance-hub/security/)
<!-- readme:docs-end -->

<!-- readme:auto-start -->

## 🏗️ Architecture Overview

Unified Home Assistant Finance & Banking Hub (FinTS 3.0, PayPal & Klarna via PSD2/Open Banking, Trade Republic, Trading 212, Alpaca Markets, Finanzfluss Copilot) with dynamic deduplication & Finance Copilot UI (`v2.1.0`)

- **Type:** `ha-integration`
- **Repository:** `https://github.com/FaserF/ha-finance-hub`
- **HA Domain:** `finance_hub` (`cloud_polling`)
- **Detected CLI Flags:** 3 option(s)

## 📋 Prerequisites

- Home Assistant `2025.1.0+`
- HACS / Home Assistant Marketplace (recommended) or manual copy

## 🚀 Quickstart

1. Install via **Home Assistant Marketplace (fka HACS)** or copy `custom_components/finance_hub` into your HA `/config/custom_components/`.
2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration** and select **Finance & Banking Hub**.

## ⚙️ Configuration

| Key | Scope | Type | Description |
| :--- | :--- | :--- | :--- |
| `bank_selection` | `config:user` | `string/auto` | Search IBAN, BLZ, Bank, or Broker |
| `tr_method` | `config:tr_hint` | `string/auto` | Connection Method |
| `bank_code` | `config:fints_setup, config:reconfigure` | `string/auto` | Bank Code / BLZ (8 digits, e.g. 50010517) |
| `login` | `config:fints_setup, config:reconfigure` | `string/auto` | Online Banking Login / Username |
| `pin` | `config:fints_setup, config:reauth_confirm, config:reconfigure, config:tr_native, config:reauth_confirm_tr_native` | `string/auto` | Online Banking PIN / Password |
| `server` | `config:fints_setup, config:reconfigure` | `string/auto` | FinTS Server URL (HTTPS required) |
| `customer_id` | `config:fints_setup, config:reconfigure` | `string/auto` | Customer ID / Kunden-ID (optional) |
| `product_id` | `config:fints_setup, config:reconfigure, options:init` | `string/auto` | FinTS Product ID (leave default) |
| `reuse_existing_key` | `config:eb_credentials` | `string/auto` | Reuse existing Enable Banking certificate (recommended) |
| `eb_key_file` | `config:eb_credentials` | `string/auto` | Upload separate Enable Banking Private Key (.pem, optional) |
| `eb_app_id` | `config:eb_credentials` | `string/auto` | Application ID (auto-filled from filename / existing entry) |
| `eb_private_key` | `config:eb_credentials` | `string/auto` | Or paste RSA Private Key (PEM) manually |
| `eb_country` | `config:eb_credentials` | `string/auto` | Country Code (e.g. DE, AT, NL, BE, FR, GB, ES) |
| `eb_redirect_url` | `config:eb_credentials` | `string/auto` | Redirect URL (leave default unless customized) |
| `eb_aspsp_name` | `config:eb_select_bank` | `string/auto` | Bank / Institution |
| `eb_psu_type` | `config:eb_select_bank` | `string/auto` | Account Type (Personal / Business) |
| `auth_code` | `config:eb_authorize` | `string/auto` | Authorization Code or Full Callback URL |
| `phone_number` | `config:tr_native, config:reauth_confirm_tr_native` | `string/auto` | Phone Number (e.g. +491701234567) |
| `session_token` | `config:tr_native, config:reauth_confirm_tr_native` | `string/auto` | Session Token (optional fallback) |
| `refresh_token` | `config:tr_native, config:reauth_confirm_tr_native` | `string/auto` | Refresh Token (optional fallback) |
| `code` | `config:tr_mfa_push, config:tr_mfa` | `string/auto` | Verification code (optional — leave blank for App Push) |
| `api_key` | `config:trading212` | `string/auto` | API Key |
| `api_secret` | `config:trading212` | `string/auto` | API Secret |
| `environment` | `config:trading212` | `string/auto` | Environment |
| `api_key_id` | `config:alpaca` | `string/auto` | API Key ID |
| `api_secret_key` | `config:alpaca` | `string/auto` | API Secret Key |
| `trading_mode` | `config:alpaca` | `string/auto` | Trading Mode |
| `email` | `config:finanzfluss` | `string/auto` | Email |
| `password` | `config:finanzfluss` | `string/auto` | Password |
| `otp_code` | `config:finanzfluss_otp` | `string/auto` | OTP Code |
| `privacy_accepted` | `config:privacy` | `string/auto` | I understand and accept this data processing |
| `sentinel_issues_opt_in` | `config:privacy` | `string/auto` | Optional: Share redacted error & diagnostic reports via HA Sentinel |
| `sentinel_analytics_opt_in` | `config:privacy` | `string/auto` | Optional: Share anonymous usage counters via HA Sentinel |
| `scan_interval` | `options:init` | `option` | Update Interval in seconds |
| `transaction_days` | `options:init` | `option` | Days of transaction history to fetch (default 30) |
| `fetch_transactions` | `options:init` | `option` | Fetch account transactions |
| `tan_medium` | `options:init` | `option` | Selected TAN Medium / Mobile phone name |
| `keep_cached_on_unavailable` | `options:init` | `option` | Keep cached data when provider is temporarily unavailable |
| `keep_cache_on_remove` | `options:init` | `option` | Keep cached data when removing this integration entry |
| `included_fints_entries` | `options:init` | `option` | Connections included in Finance & Banking Hub |

## 🔌 Services & Endpoints

**Home Assistant Services:** `finance_hub.alpaca_cancel_order`, `finance_hub.alpaca_close_position`, `finance_hub.alpaca_place_order`, `finance_hub.get_holdings`, `finance_hub.get_statements`, `finance_hub.get_status_protocol`, `finance_hub.get_transactions`, `finance_hub.import_transactions`, `finance_hub.ingest_receipt`, `finance_hub.recompute_auto_budgets`, `finance_hub.review_quarantine`, `finance_hub.set_asset_override`, `finance_hub.set_budget`, `finance_hub.set_category_rule`, `finance_hub.set_exclusion`, `finance_hub.sync`, `finance_hub.trading212_cancel_all_orders`, `finance_hub.trading212_cancel_order`, `finance_hub.trading212_get_dividends`, `finance_hub.trading212_get_orders`, `finance_hub.trading212_place_limit_order`, `finance_hub.trading212_place_market_order`, `finance_hub.upsert_manual_account`, `finance_hub.yahoo_get_historical_data`, `finance_hub.yahoo_get_market_overview`, `finance_hub.yahoo_get_quote`, `finance_hub.yahoo_search_ticker`

## 🤖 Native Yahoo Finance, Trading 212 Write & Opt-In MCP Server

- **Native Yahoo Finance (replaces `yahoofinance` integration):** Configure `yahoo_watchlist_symbols` (comma-separated, e.g. `^GDAXI, IWDA.AS, AAPL`) in Hub options to create 15-minute `YahooTickerSensor` entities, plus query services `yahoo_get_quote`, `yahoo_search_ticker`, `yahoo_get_historical_data`, and `yahoo_get_market_overview`.
- **Trading 212 Write Support:** Supports `trading212_get_orders`, `trading212_get_dividends`, `trading212_place_market_order`, `trading212_place_limit_order`, `trading212_cancel_order`, and `trading212_cancel_all_orders` (live accounts always require `confirm_live: true`).
- **Opt-In MCP Server (`/api/finance_hub/mcp`):** Enable `mcp_enabled` (default `false`), set/auto-generate `mcp_api_token`, and optionally enable `mcp_allow_trading` (default `false`) to expose portfolio, banking, Yahoo market data, and Trading 212 orders via stateless Streamable HTTP MCP. See [`docs/mcp.md`](docs/mcp.md).

## 🔗 Automatic FaserF Ecosystem Connectors

| Connector | Protocol | Integration |
| :--- | :--- | :--- |
| **Home Assistant Supervisor / Core** | `native` | Standardized `faserf-ha-templates` / `faserf-addon-sdk` lifecycle & repairs |

## 🛠️ Troubleshooting

- `approval_pending`: Login not yet approved in the Trade Republic app.
- `cannot_connect`: Failed to connect to the banking server. Please verify the URL and network connection.
- `invalid_auth`: Invalid credentials or authorization rejected by the bank. Note: After 3 wrong PIN attempts, banks may temporarily lock online banking.
- `invalid_code`: Invalid verification code.
- `invalid_key`: Invalid RSA private key (.pem). Please upload a valid unencrypted PEM file from Enable Banking.
- `invalid_pin`: PIN must be 4-6 digits.
- `invalid_redirect_url`: Redirect URL must start with https:// (or `http://localhost` for local callbacks).
- `invalid_server_url`: FinTS server URL must start with https:// (plaintext http:// is blocked for security).
- `invalid_url`: Invalid URL format.
- `missing_app_id`: Application ID is required (rename the file to UUID.pem or enter it manually).
- `no_bank_found`: No matching bank found. Select Manual / Other Bank, Other European Bank (PSD2), or go back to change your search.
- `no_results`: No matching results found. Please adjust your search.

<!-- readme:auto-end -->

<!-- readme:install-start -->
<!-- ha-marketplace:exclude-start -->
## 📦 Installation

### Home Assistant Marketplace (fka HACS) (Recommended)

1. Open **Home Assistant Marketplace** (or **HACS**) in Home Assistant.
2. Search for **ha-finance-hub** (or add `https://github.com/FaserF/ha-finance-hub` as a custom repository).
3. Download the integration and restart Home Assistant.
4. Add the integration via **Settings → Devices & Services → Add Integration** (`finance_hub`).

> 💡 **Browse all FaserF Home Assistant integrations & add-ons:** [https://fabiseitz.de/ha](https://fabiseitz.de/ha)

<!-- ha-marketplace:exclude-end -->
<!-- readme:install-end -->

<!-- readme:support-start -->
## ❤️ Support This Project

> I maintain this project in my **free time** — bug hunting, new features, and testing on real hardware. Every donation helps keep open-source projects independent and 100% free.

<div align="center">

[![GitHub Sponsors](https://img.shields.io/badge/Sponsor%20on-GitHub-%23EA4AAA?style=for-the-badge&logo=github-sponsors&logoColor=white)](https://github.com/sponsors/FaserF)&nbsp;&nbsp;
[![PayPal](https://img.shields.io/badge/Donate%20via-PayPal-%2300457C?style=for-the-badge&logo=paypal&logoColor=white)](https://paypal.me/FaserF)

</div>

More sponsorship options: [https://github.com/sponsors/FaserF](https://github.com/sponsors/FaserF)
<!-- readme:support-end -->

<!-- readme:footer-start -->
## 🤖 Autonomous Agent Commands

Interact with `faserf-hermes-agent[bot]` in issues and pull requests:

- `@faserf-hermes-agent review` — Request an on-demand automated code review.
- `@faserf-hermes-agent resolve` — Request autonomous investigation and bugfix PR generation.
- `@faserf-hermes-agent help` — Display supported commands and capabilities.

## 🤝 Contributing

Contributions, issues, and feature requests are welcome via the [issues page](https://github.com/FaserF/ha-finance-hub/issues).

## 📄 License

Distributed under the [MIT License](LICENSE).
<!-- readme:footer-end -->
