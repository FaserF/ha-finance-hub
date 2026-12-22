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

<!-- readme:custom-start -->
A unified, privacy-focused Home Assistant **Finance & Banking Hub** (`finance_hub`) combining German/Austrian **FinTS 3.0 / HBCI**, European **PSD2 / Open Banking** (Enable Banking — including **PayPal**, **Klarna**, Revolut, N26, C24, Wise, bunq, Tomorrow, Qonto, SumUp & 2,500+ EU institutions), **Trade Republic** (Native v2 API + WebSocket keep-alive), **Trading 212**, **Alpaca Markets** (Paper & Live with `confirm_live` guard), and **Finanzfluss Copilot** — powered by a 5-tier dynamic cross-source deduplication engine and the **Finance Copilot** embedded UI.

> [!NOTE]
> **Unified Finance & Banking Hub:** `FaserF/ha-finance-hub` (formerly `FaserF/ha-fints`) consolidates and replaces the official [Home Assistant Core `fints`](https://www.home-assistant.io/integrations/fints/) integration, [`SurfHost/ha-enablebanking`](https://github.com/SurfHost/ha-enablebanking) (PSD2 / Enable Banking basis), [`FaserF/ha-traderepublic`](https://github.com/FaserF/ha-traderepublic), [`FaserF/ha-trading212`](https://github.com/FaserF/ha-trading212), [`FaserF/ha-alpaca-markets`](https://github.com/FaserF/ha-alpaca-markets), [`FaserF/ha-finanzfluss`](https://github.com/FaserF/ha-finanzfluss), and [`FaserF/ha-moneymanager`](https://github.com/FaserF/ha-moneymanager) into one maintained integration. Active entries from all legacy domains (`fints`, `traderepublic`, `trading212`, `alpaca_markets`, `finanzfluss`, `moneymanager`) are **automatically migrated & deduplicated** on startup.

---

## 🔗 Quick Links

| | | | |
| :--- | :--- | :--- | :--- |
| [🏦 Providers](#-supported-providers) | [🇪🇺 Open Banking Guide](#-open-banking-psd2--enable-banking-setup) | [✨ Features](#-features) | [🔀 Deduplication](#-cross-source-deduplication) |
| [🚀 Installation & Migration](#-installation) | [⚙️ Configuration](#️-configuration) | [📊 Entities](#-entities) | [🛠️ Services](#️-services) |
| [🤖 Automations](#-automation-examples) | [🛡️ Security](SECURITY.md) | [❓ Troubleshooting](#-troubleshooting) | [📄 License](LICENSE) |

---

## 🏦 Supported Providers

| Provider | Coverage | Cash & Balances | Depot / Holdings | Transactions | Special Capabilities |
|---|---|---|---|---|---|
| **FinTS 3.0 / HBCI** | 1,200+ DE / AT Banks | ✅ | ✅ | ✅ | Universal IBAN/BLZ directory search, TAN / 2FA status |
| **PSD2 / Open Banking (Enable Banking)** | **PayPal, Klarna** & 2,500+ EU Banks | ✅ | ❌ *(Cash only)* | ✅ | **PayPal**, **Klarna**, Revolut, N26, C24, Wise, bunq, Tomorrow, Qonto, SumUp, Holvi, Monese, Openbank, Vivid |
| **Trade Republic (Native v2)** | Dedicated Broker | ✅ + ECB Interest | ✅ (ISIN, PnL, Qty) | ✅ (Timeline) | App Push / 2FA, `tr_refresh` persistent keeper, Savings Plans, Tax Exemption |
| **Trading 212** | Dedicated Broker | ✅ | ✅ (Invest, ISA, Pies) | ✅ (Orders/Divs) | Pie breakdown, pending orders, live/demo environment |
| **Alpaca Markets** | US Stocks & Crypto | ✅ (Buying Power) | ✅ | ✅ (Orders) | Market clock, Paper & Live trading services (`confirm_live` safety guard) |
| **MoneyManager (Local)** | Local PC Manager | ✅ (Supplemental) | ❌ | ✅ (Supplemental) | Lowest-priority cash/ledger fallback, persistent offline cache, 10s retry sync button |
| **Finanzfluss Copilot** | Multi-Bank Aggregator | ✅ | ✅ | ❌ | Tracks external banks, depots, crypto, and real estate |
| **Manual & CSV Accounts** | Any Bank / Cash / Loan | ✅ | ✅ *(Overrides)* | ✅ *(CSV/JSON)* | `ing_csv`, `revolut_csv`, `generic_csv`, `json` import |

---

## ✨ Features

- **Finance Copilot Embedded UI (5-Tab Mobile-First Panel)**: Native Home Assistant sidebar panel (`Übersicht · Konten · Portfolio · Cashflow · Mehr`) with overflow-proof mobile topbar, no overlapping FAB/gear controls, personal greeting & Financial Briefing strip, calm clickable status pill with inline Trade Republic re-auth, strict auto-detected DE/EN localization, and global bank/asset-class filters.
- **Monotone Charts, Historical Portfolio Curve & Outage Guards**: Fritsch-Carlson monotone cubic Hermite interpolation eliminates curve overshoot; boot-race snapshot guard and 21-day outage dip repair protect net-worth history; daily EUR portfolio & TWROR reconstruction uses JustETF `performance-chart` data as primary source (with Yahoo Finance fallback).
- **Always-On Portfolio X-Ray & Clean ETF Names**: Portfolio X-Ray (Regions, Countries, Sectors, Currencies, Top 10 Holdings, weighted TER) computes directly for the panel even when optional HA sensor entities are disabled, enriching ticker codes with human-readable ETF/security names from JustETF and Finanzfluss Informer.
- **Safe-to-Spend Forecast & Contracts/Fixed Costs**: Finanzguru-inspired monthly budget forecast (`expected_income` via override or 6-month median minus month expenses and upcoming fixed costs) with configurable payday, active/inactive contract separation, typical charge day, and price-hike alerts.
- **Canonical Bank Grouping & Privacy-First Sanitization**: Unifies provider aliases (e.g. `ING Deutschland` → `ING`), filters `01_depot` ghost rows out of cash accounts, collapses €0 accounts by default, masks IBANs (`DE89 **** **** **** **12 34`), strips phones/emails/IPs/mode tags (`(Live)`, `(Paper)`, `(PSD2)`) from titles and labels, scrubs credentials from diagnostics/logs, and gates live Alpaca orders with `confirm_live: true`.
- **Local SQLite DB (Default) & Optional MariaDB Persistence (`core_mariadb`)**: By default, all transactions, snapshots, positions, rules, budgets, X-Ray, MoneyManager data, macro cache, and provider offline caches/tokens are stored locally in `.storage/finance_hub.db` (SQLite) with full feature parity and configurable retention (`retention_days = 0` for unlimited). When `core_mariadb` or an external MariaDB server is detected/enabled, all tables and `fints_kv_store` sync seamlessly to MariaDB (recommended for large datasets and many banks/brokers).
- **Live 1:1 Config Flow ↔ Web UI Sync**: Every Hub and per-connection setting can be viewed and edited live in both Home Assistant's Options Flow and the Web UI (`Accounts & Import` → `Live Settings`).
- **Official Macroeconomic & Interest Rate Benchmarks**: Curated 7-day cached (configurable `1`–`30` days) indicators from **ECB Data Portal (SDMX 2.1)**, **Deutsche Bundesbank SDMX API**, **Eurostat Dissemination API**, and optional **Destatis GENESIS** (ECB Leitzins, EURIBOR 3M/12M, €STR, DE Tagesgeld/Festgeld Ø, 10Y AAA Yield, DE/EA Inflation & Core, EUR/USD & EUR/CHF).

---

## 🔀 Cross-Source Deduplication

Multiple providers for the same institution (e.g., Native Trade Republic + Trade Republic PSD2 + Finanzfluss) can run simultaneously without double-counting:

| Priority Tier | Source | Role |
|---|---|---|
| **Tier 1** | **Native Broker** (`Trade Republic`, `Trading 212`, `Alpaca`) | Authoritative for depot positions, ISINs, buy-in, savings plans, and order actions |
| **Tier 2** | **FinTS 3.0 / HBCI** | Authoritative for German/Austrian checking, savings, and FinTS depots |
| **Tier 3** | **PSD2 / Enable Banking** | European Open Banking cash/transactions & fallback when FinTS is unavailable |
| **Tier 4** | **Finanzfluss Copilot** | Fills remaining banks, crypto, and real estate not covered by Tiers 1–3 |
| **Tier 5** | **Manual & CSV Accounts** | Offline cash, loans, and custom asset overrides |

---

## 🇪🇺 Open Banking (PSD2 / Enable Banking) Setup

Connect **PayPal**, **Klarna**, **Revolut**, **N26**, **C24 Bank**, **Wise**, **bunq**, **Tomorrow**, **Qonto**, **SumUp**, **Holvi**, **Monese**, **Openbank**, **Vivid Money**, or any of **2,500+ European banks** in 4 steps:

| Institution | Country | Supported Data | Notes |
|---|---|---|---|
| **PayPal** | `LU` / EU | Balance & Transactions | Connect directly via **PayPal (PSD2 / Open Banking)** preset |
| **Klarna** | `SE` / `DE` / EU | Balance & Transactions | Connect directly via **Klarna (PSD2 / Open Banking)** preset |
| **Revolut / Wise / bunq / Monese** | `LT` / `BE` / `NL` / `GB` | Multi-currency Cash & Transactions | Personal & Business (`psu_type`) supported |
| **N26 / C24 / Tomorrow / Vivid / Openbank** | `DE` / EU | Checking, Spaces & Pockets | Real-time PSD2 OAuth2 consent |
| **Qonto / SumUp / Holvi** | `FR` / `IE` / `FI` | Business Accounts & Transactions | Select **Business** if prompted for account type |
| **ING / DKB / Trade Republic** | `DE` | Cash & Transactions (Fallback) | Native / FinTS recommended for depots & securities |

### Step-by-Step Setup

1. **Create an Enable Banking Production App:**
   - Sign in at the **[Enable Banking Control Panel](https://enablebanking.com/cp/applications)**.
   - Click **Create New Application** and choose **Production** *(Sandbox apps only expose Mock banks and will be rejected during setup)*.
   - Set **Redirect URL** to `https://enablebanking.com/` *(or your own HTTPS callback URL)*.
   - Download the generated RSA private key file (`<APP_UUID>.pem`).
2. **Start the Finance & Banking Hub Setup:**
   - Click the button below (or go to **Settings → Devices & Services → Add Integration → Finance & Banking Hub**):

3. **Select Your Provider & Upload `.pem` Key:**
   - Pick **PayPal**, **Klarna**, **Revolut**, **N26**, or **Other European Bank (PSD2)** (or type the bank name in the search box).
   - Upload your `<APP_UUID>.pem` file — the **Application ID** is **auto-detected** from the filename!
   - When adding a 2nd/3rd PSD2 bank (e.g., PayPal + Klarna + Revolut), keep **Reuse existing Enable Banking certificate** enabled — no re-upload needed.
4. **Approve Consent & Paste Callback URL:**
   - Click the generated authorization link, sign in with your bank/PayPal/Klarna, approve the 90-day PSD2 read-only consent, and paste the redirected callback URL (`?code=...`) back into Home Assistant.

> [!TIP]
> **PSD2 Rate Limits & 90-Day Renewal:** Finance & Banking Hub enforces Enable Banking's 4-requests/day PSU quota using persistent caching, and automatically raises a **Home Assistant Repair** notification 8–14 days before your 90-day consent expires so you can renew in 1 click.

<details>
<summary>🏦 <strong>1. FinTS 3.0 / HBCI</strong> — 1,200+ German &amp; Austrian Banks</summary>

| Institution | BLZ Example | FinTS Server URL |
|---|---|---|
| **Sparkasse** | *Varies by city* | `https://banking-*.s-fints-pt-*.de/fints30` |
| **1822direkt** | `50050201` | `https://banking-hes.s-fints-pt-hes.de/fints30` |
| **DKB (Deutsche Kreditbank)** | `12030000` | `https://banking-dkb.s-fints-pt-dkb.de/fints30` |
| **ING-DiBa** | `50010517` | `https://fints.ing-diba.de/fints/` |
| **Volksbanken / Raiffeisenbanken (Atruvia)** | *Varies by city* | `https://fints1.atruvia.de/cgi-bin/hbciservlet` |
| **GLS Bank / Meine Bank / PSD** | `43060967` | `https://fints1.atruvia.de/cgi-bin/hbciservlet` |
| **Deutsche Bank / Norisbank** | `10070000` | `https://fints.deutsche-bank.de/fints` |
| **Postbank** | `10010010` | `https://fints.postbank.de/fints/` |
| **Commerzbank** | `10040000` | `https://fints1.commerzbank.de/fints` |
| **Consorsbank** | `76030080` | `https://brokerage-hbci.consorsbank.de/hbci` |

- **Setup**: Select **FinTS 3.0 / HBCI**, paste an IBAN / 8-digit BLZ / bank name, enter your online banking username (*Legitimations-ID* / *VR-NetKey*) and PIN, and approve any initial 2FA/TAN prompt in your banking app.

</details>

<details>
<summary>📈 <strong>2. Trade Republic (Native v2), Trading 212, Alpaca &amp; Finanzfluss</strong></summary>

- **Trade Republic (Companion Add-on Default)**: Auto-discovers the active **Trade Republic Session Keeper** add-on (`605cee21_traderepublic` / `edfe50eb_traderepublic`, port `8095`) for permanent 24/7 WebSocket & QR login (standalone `ha-traderepublic` integration is obsolete). Direct REST/App-Push, manual `tr_session` cookie import, and PSD2 (Enable Banking, cash-only) remain available as fallbacks:

| TR Mode | Pros | Cons |
|---|---|---|
| **Companion Add-on *(Default)*** | 24/7 Chromium keeper, QR login, survives HA restarts, handles AWS WAF | Extra add-on container (~250 MB RAM) |
| **Direct REST / App-Push *(Fallback)*** | No add-on needed, quick setup | `tr_refresh` may be rejected (HTTP 401) by Trade Republic |
| **Manual Cookie *(Fallback)*** | Instant workaround via `tr_session` | Short-lived; requires manual re-paste |
| **PSD2 / Enable Banking** | Official Open Banking OAuth2 | Cash account & transactions only (no depot/positions) |

- **Trade Republic Setup Details**: Enter phone number (`+49...`) and 4-digit PIN, then confirm the 4-digit App Push / SMS code. `TradeRepublicWSKeeper` rotates sessions and deduplicates automatically against existing FinTS/PSD2/legacy `traderepublic` entries.
- **Trading 212**: Enter your Trading 212 API Key & Secret (`live` or `demo`), toggle Pie/Position sensors, and track cash, dividends, and investments.
- **Alpaca Markets**: Enter `api_key_id` & `api_secret_key` (`paper` or `live`). Supports portfolio tracking, market status, and order services (`alpaca_place_order`, `alpaca_cancel_order`, `alpaca_close_position`).
- **Finanzfluss Copilot**: Sign in with your Finanzfluss email & password to sync aggregated net worth, depots, crypto, and real estate.

</details>

---

<!-- ha-marketplace:exclude-start -->
## 🚀 Installation

### Home Assistant Marketplace (fka HACS) (Recommended)

1. Click the **Open in Marketplace** button above (or add `https://github.com/FaserF/ha-finance-hub` under **Marketplace → ⋮ → Custom repositories**, Category: **Integration**).
2. Click **Download** and **Restart Home Assistant**.
3. Click **Add Integration** above (or go to **Settings → Devices & Services → Add Integration → Finance & Banking Hub**).

> [!IMPORTANT]
> **Upgrading from `ha-fints` (`fints` → `finance_hub` domain rename):**
> If Home Assistant Marketplace / HACS shows:
> *"The update could not be started: FaserF/ha-finance-hub changed its domain from fints to finance_hub, uninstall it and install it again."*
>
> 1. **Do NOT delete your integration entries** under **Settings → Devices & Services** — your existing bank/broker configurations will be preserved!
> 2. Open **Marketplace / HACS**, **Remove / Uninstall** the old `ha-fints` / `fints` repository, then click the **Open in Marketplace** badge above to **Download `FaserF/ha-finance-hub`**.
> 3. **Restart Home Assistant** — all active entries from `fints`, `traderepublic`, `trading212`, `alpaca_markets`, and `finanzfluss` migrate automatically into `finance_hub` and legacy repos are cleaned up.

### Manual Installation

1. Download the latest release from [GitHub Releases](https://github.com/FaserF/ha-finance-hub/releases).
2. Extract and copy `custom_components/finance_hub` into `config/custom_components/`.
3. Restart Home Assistant and click the **Add Integration** badge above.

<!-- ha-marketplace:exclude-end -->

---

## ⚙️ Configuration

<details>
<summary>⚙️ <strong>Options Flow Settings</strong></summary>

- **Update Interval**: Polling frequency in seconds (default: `14400` / 4h, min `1800` / 30m for FinTS/PSD2).
- **TAN Medium**: Device name for multi-device push TAN setups.
- **Inflation Rate**: `auto` (ECB Germany HICP API) or `manual` custom annual percentage.
- **Fetch Account Transactions**: Enable/disable automatic transaction polling.
- **MariaDB Persistence (Recommended for Large Datasets)**: Enable `mariadb_enabled` (e.g. `core-mariadb` / `fints_wealth`) when using many banks/brokers or multi-year transaction histories. Set `retention_days` to `0` (default) for **unlimited** retention; without MariaDB, local JSON `.storage` caps at 10,000 transactions and 1,825 snapshots.
- **Granular Position Sensors**: Opt-in per-ISIN/ticker sensors (`enable_granular_entities`).

</details>

---

## 📊 Entities

<details>
<summary>🏦 <strong>Per-Bank &amp; Account Entities</strong> (Sensors, Binary Sensor &amp; Button)</summary>

| Entity | Platform | Description | State / Unit | Key Attributes |
|---|---|---|---|---|
| **Bank Connection** | `binary_sensor` | Gateway health & 2FA/TAN status | `connectivity` | `bank_name`, `bank_code`, `active_tan_method`, `tan_challenge_required`, `last_update` |
| **Total Bank Balance** | `sensor` | Cumulative liquid balance across cash accounts | `EUR` (`total`) | `account_count`, `bank_code`, `bank_name`, `last_update` |
| **Total Depot Value** | `sensor` | Cumulative securities value across depots | `EUR` (`total`) | `depot_count`, `bank_name`, `last_update` |
| **Account Balance** | `sensor` | Individual checking/savings balance | `EUR` (`total`) | `iban`, `owner_name`, `product_name`, `last_update` |
| **Latest Transaction** | `sensor` | Most recent transaction amount & metadata | `EUR` (`measurement`) | `iban`, `date`, `purpose`, `applicant_name`, `currency` |
| **Depot Holdings** | `sensor` | Individual depot valuation & holdings list | `EUR` (`total`) | `holdings_count`, `holdings` (ISIN, name, pieces, market_value, profit_loss) |
| **Sync Bank Data** | `button` | Immediate refresh trigger | — | — |

</details>

<details>
<summary>💼 <strong>Wealth &amp; Portfolio Hub Entities</strong></summary>

| Entity | Default | Description | State / Unit |
|---|---|---|---|
| **Aggregated Net Worth** | Enabled | Combined net worth across all providers & manual accounts | `EUR` (`total`) |
| **Total Cash & Savings** | Enabled | Liquid cash grouped by Girokonto, Tagesgeld, Festgeld, Verrechnungskonto | `EUR` (`total`) |
| **Projected Annual Interest** | Enabled | Yearly interest projection (links Trade Republic to ECB rate) | `EUR` (`total`) |
| **Aggregated Depot Value** | Enabled | Combined securities value, invested capital, and unrealized PnL | `EUR` (`total`) |
| **ETFs / Stocks / Crypto Total** | Enabled | Per-asset-class valuation breakdowns | `EUR` (`total`) |
| **Income / Expenses / Net Cashflow / Savings Rate (30d)** | Enabled | Rolling 30-day cashflow analytics (internal transfers excluded) | `EUR` / `%` |
| **Top Stock / Flop Stock** | Enabled | Best and worst performing holdings | text |
| **Inflation-Adjusted Net Worth** | Disabled | Purchasing power adjusted by ECB HICP | `EUR` (`total`) |
| **Budget Remaining / Subscriptions Cost / Tracked Tx** | Disabled | Budget headroom, recurring subscriptions, tx counter | `EUR` / count |

</details>

---

## 🛠️ Services

<details>
<summary>🛠️ <strong>All 13 Services Reference</strong></summary>

| Service | Description | Key Parameters |
|---|---|---|
| `finance_hub.sync` | Trigger immediate refresh for one or all entries | `entry_id` (optional) |
| `finance_hub.get_transactions` | Query deduplicated transactions (supports response) | `iban`, `start_date`, `end_date`, `limit` |
| `finance_hub.get_holdings` | Query depot holdings for an account | `account`, `entry_id` |
| `finance_hub.get_statements` | Fetch historical PDF/CAMT bank statements | `iban`, `start_date`, `end_date` |
| `finance_hub.get_status_protocol` | Inspect FinTS status/error protocol | `entry_id` |
| `finance_hub.import_transactions` | Import CSV/JSON (`ing_csv`, `revolut_csv`, `generic_csv`, `json`) | `account_id`, `source_type`, `content` |
| `finance_hub.upsert_manual_account` | Create/update manual cash, loan, or asset account | `account_id`, `name`, `balance`, `interest_rate` |
| `finance_hub.set_category_rule` | Create custom transaction categorization rule | `pattern`, `category` |
| `finance_hub.set_budget` | Set monthly spending limit per category | `category`, `limit` |
| `finance_hub.set_asset_override` | Override asset class or region/sector metadata | `isin`, `asset_class` |
| `finance_hub.alpaca_place_order` | Place Paper or Live order (`confirm_live: true` required for Live) | `entry_id`, `symbol`, `qty`, `side`, `type`, `confirm_live` |
| `finance_hub.alpaca_cancel_order` | Cancel an open Alpaca order | `entry_id`, `order_id` |
| `finance_hub.alpaca_close_position` | Close an open Alpaca position | `entry_id`, `symbol`, `confirm_live` |

</details>

---

## 🤖 Automation Examples

Ready-to-use, configurable Home Assistant Blueprints (supporting **HA Companion App** and **Telegram** notifications) are included in [`blueprints/automation/finance_hub/`](blueprints/automation/finance_hub/):

- [`transaction_notify.yaml`](blueprints/automation/finance_hub/transaction_notify.yaml): Instant notifications on new ING, Trade Republic, Revolut, or PayPal transactions (with configurable min amount).
- [`reauth_2fa_notify.yaml`](blueprints/automation/finance_hub/reauth_2fa_notify.yaml): Alerts when a bank/broker needs 2FA/TAN approval, PSD2 consent renewal, or goes offline.
- [`budget_alert_notify.yaml`](blueprints/automation/finance_hub/budget_alert_notify.yaml): Alerts when remaining monthly budget drops below a threshold.

<details>
<summary>🔔 <strong>Notify on TAN/2FA Challenge or Large Expense</strong></summary>

```yaml
alias: "Finance Hub: Notify on TAN / Re-auth Required"
trigger:
  - platform: state
    entity_id: binary_sensor.fints_bank_connection
    to: "off"
action:
  - service: notify.mobile_app_pixel
    data:
      title: "Finance Hub Action Required"
      message: "Please confirm 2FA / TAN in your banking app."
```

</details>

---

## ❓ Troubleshooting

<details>
<summary>💡 <strong>Common Issues &amp; Solutions</strong></summary>

- **Trade Republic `HTTP 401` after restart**: Re-authenticate once via the Reauth prompt so `TradeRepublicWSKeeper` stores a fresh `tr_refresh` token; subsequent restarts rotate automatically.
- **FinTS Rate Limits / `9010` errors**: Keep `update_interval` ≥ 1800 s and avoid rapid manual `sync` calls.
- **Duplicate Accounts**: Cross-source deduplication merges overlapping institutions; you can also exclude individual entries in **Options Flow**.

</details>

---

## 🙏 Credits & Acknowledgements

- **[Home Assistant Core `fints`](https://www.home-assistant.io/integrations/fints/)** — Original Home Assistant FinTS 3.0 / HBCI integration concept.
- **[SurfHost/ha-enablebanking](https://github.com/SurfHost/ha-enablebanking)** — Basis and inspiration for the PSD2 / Open Banking (Enable Banking) integration, RS256 JWT authentication, ASPSP consent flow, and `ITAV > CLBD` balance priority logic.
- **[ECB Data Portal (SDMX 2.1 REST API)](https://data.ecb.europa.eu/)** — Official ECB key policy interest rates (`DFR`, `MRR`, `MLF`), EURIBOR, €STR, Eurozone AAA 10Y yields, HICP, and daily reference exchange rates (`EXR`).
- **[Deutsche Bundesbank SDMX API](https://api.statistiken.bundesbank.de/)** — Official German household MFI deposit interest rate statistics (`BBIM1`: *Tagesgeld Ø* & *Festgeld ≤1J Ø*).
- **[Eurostat Dissemination API](https://ec.europa.eu/eurostat/web/main/data/web-services)** — Official European & German HICP and Core HICP inflation series (`prc_hicp_minr`).
- **[Statistisches Bundesamt (Destatis / GENESIS)](https://genesis.destatis.de/)** — Optional official German national Consumer Price Index (*Verbraucherpreisindex*, `61111-0001`).
- **[JustETF](https://www.justetf.com/)** — ETF look-through X-Ray breakdowns (regions, countries, sectors, top holdings, TER), clean ETF display names, and EUR daily `performance-chart` price history.
- **[Finanzfluss](https://www.finanzfluss.de/) (Copilot & Informer)** — Multi-bank aggregation support, security search/metadata enrichment, and portfolio analytics UX inspiration.
- **[Finanzguru](https://finanzguru.de/)** — UX inspiration for the Safe-to-Spend monthly forecast model and Contracts & Fixed Costs tracking.
- **[Yahoo Finance](https://finance.yahoo.com/)** — Fallback quotes, charts, and daily historical price resolution.
- **[Fritsch & Carlson (1980)](https://doi.org/10.1137/0717021)** — Monotone piecewise cubic Hermite interpolation algorithm preventing visual curve overshoot in charts.
<!-- readme:custom-end -->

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
