<p align="center">
  <img src="https://raw.githubusercontent.com/FaserF/ha-finance-hub/main/custom_components/finance_hub/brand/logo.png" alt="FinTS Banking Logo" width="360">
</p>

# Finance & Banking Hub for Home Assistant

<!-- ha-marketplace:exclude-start -->
[![GitHub Release](https://img.shields.io/github/release/FaserF/ha-finance-hub.svg?style=flat-square)](https://github.com/FaserF/ha-finance-hub/releases)
[![Downloads (Current release)](https://img.shields.io/github/downloads/FaserF/ha-finance-hub/latest/finance_hub.zip?label=Downloads%20(Current%20release)&style=flat-square)](https://github.com/FaserF/ha-finance-hub/releases)
[![License](https://img.shields.io/github/license/FaserF/ha-finance-hub.svg?style=flat-square)](LICENSE)
[![Home Assistant Marketplace (fka HACS)](https://img.shields.io/badge/Home_Assistant-Marketplace-41BDF5.svg?style=flat-square&logo=homeassistant&logoColor=white)](https://www.home-assistant.io)
[![CI Orchestrator](https://github.com/FaserF/ha-finance-hub/actions/workflows/ci-orchestrator.yml/badge.svg)](https://github.com/FaserF/ha-finance-hub/actions/workflows/ci-orchestrator.yml)
<!-- ha-marketplace:exclude-end -->

A unified, privacy-focused Home Assistant **Finance & Banking Hub** (`finance_hub`) combining German/Austrian **FinTS 3.0 / HBCI** online banking, European **PSD2 / Open Banking** (Enable Banking), **Trade Republic** (Native v2 App Push/2FA API + WebSocket keep-alive), **Trading 212**, **Alpaca Markets** (Paper & Live with `confirm_live` guard), and **Finanzfluss Copilot** — with a 5-tier dynamic cross-source deduplication engine and the **Finance Copilot** UI.

> [!NOTE]
> **Unified Finance & Banking Hub (Consolidated):** `FaserF/ha-finance-hub` (formerly `FaserF/ha-fints`) consolidates [`FaserF/ha-traderepublic`](https://github.com/FaserF/ha-traderepublic), [`FaserF/ha-trading212`](https://github.com/FaserF/ha-trading212), [`FaserF/ha-alpaca-markets`](https://github.com/FaserF/ha-alpaca-markets), and [`FaserF/ha-finanzfluss`](https://github.com/FaserF/ha-finanzfluss) into one maintained integration. Active entries from all 5 legacy domains (`fints`, `traderepublic`, `trading212`, `alpaca_markets`, `finanzfluss`) are **automatically migrated** on startup and legacy entries are cleanly disabled.
>
> **Dynamic Cross-Source Deduplication:** Multiple providers for the same institution (e.g. Native Trade Republic + Trade Republic PSD2 + Finanzfluss, or FinTS ING + Finanzfluss ING) can remain active simultaneously. The 5-tier priority engine (`Native Broker > FinTS > PSD2 > Finanzfluss > Manual`) automatically merges fields (IBAN, ISIN, interest rate), prevents double-counting, and falls back seamlessly if a primary source goes offline.

---

## 🧭 Quick Links

| | | | |
| :--- | :--- | :--- | :--- |
| [✨ Features](#-features) | [🏦 Supported Banks](#-supported-banks) | [📦 Installation](#-installation) | [⚙️ Configuration](#️-configuration) |
| [🛡️ Security](SECURITY.md) | [📊 Entities](#-entities) | [🧱 Services](#-services) | [🤖 Automations](#-automation-examples) |
| [❓ Troubleshooting](#️-troubleshooting) | [🧑‍💻 Development](AGENTS.md) | [💖 Sponsors](.github/FUNDING.yml) | [📄 License](LICENSE) |

---

## ✨ Features

- **Direct FinTS & Multi-Broker Connections**: Communicates directly via HTTPS with FinTS 3.0/HBCI banks and native broker APIs (Trade Republic, Trading 212, Alpaca), or via Enable Banking for European PSD2 Open Banking.
- **Universal Search Onboarding**: Type an IBAN, 8-digit BLZ, or bank/broker name in a single search box — BLZ, FinTS HTTPS URL, and bank-specific login hints are auto-filled automatically.
- **Multi-Account Support**: Automatically detects and creates sensors for all SEPA accounts associated with your login (checking, savings, money market).
- **Accurate Balances**: Real-time monetary sensors with currency support (`EUR`) and `total` state class for long-term statistics and Energy/Finance dashboards.
- **Aggregated Total Balance**: Automatically tracks the cumulative balance across all accounts at a financial institution.
- **Transaction Tracking**: Dedicated sensors for recent booking activity, transaction amounts, applicant names, and purpose strings.
- **Connectivity & TAN Status**: Binary sensors indicate gateway health and alert when PSD2 Two-Factor (SCA / TAN) challenges arise.
- **On-Demand Synchronization**: Button entity and `finance_hub.sync` service to refresh data outside scheduled intervals.
- **Privacy Masking**: IBANs are masked (`DE89 **** **** **** **12 34`) and credentials (PIN, login) are scrubbed from diagnostics and logs.
- **Native Trade Republic & Multi-Broker Hub**: Built-in **Native Trade Republic API** (App Push / 2FA, `tr_refresh` restart-survival, full Depot, Savings Plans, Tax Exemption) plus automatic migration from legacy `ha-traderepublic` and auto-discovery of `trading212`.
- **Finance Copilot PLUS UI**: Native embedded Home Assistant sidebar panel with interactive Net Worth & Performance charts, Portfolio X-Ray (Regions/Countries/Sectors/Currencies/Top Holdings/TER), Cash & Interest Hub, Cashflow/Budgets/Subscriptions, and inline Accounts/CSV Import manager.
- **Persistent History & CSV Backfill**: Stores deduplicated transactions and daily net-worth snapshots in `.storage/`, with CSV/JSON import (`ing_csv`, `revolut_csv`, `generic_csv`, `json`) and manual external accounts (e.g., Revolut, cash, loans).
- **Cashflow & Portfolio Analytics**: Computes monthly income, expenses, balance, savings rate, internal-transfer deduplication, recurring subscription detection, monthly budgets, asset-class breakdowns (ETFs, Stocks, Crypto), and Top/Flop movers.
- **Asynchronous Architecture**: Fully non-blocking execution using Home Assistant's executor pool to safeguard the event loop.

---

## 🏦 Supported Banks

> [!NOTE]
> Many additional banks not listed below are likely supported via FinTS 3.0 / HBCI or PSD2 Open Banking. Please check your bank's online banking documentation or contact your bank for FinTS/HBCI access details (BLZ, server URL, login ID), or select **PSD2 / Open Banking (Enable Banking)** in the setup flow to browse all live-supported European institutions.

### 1. FinTS 3.0 / HBCI

| Institution | BLZ Example | FinTS Server URL |
|---|---|---|
| **Sparkasse** | *Varies by city* | `https://banking-*.s-fints-pt-*.de/fints30` |
| **1822direkt** | `50050201` | `https://banking-hes.s-fints-pt-hes.de/fints30` |
| **DKB (Deutsche Kreditbank)** | `12030000` | `https://banking-dkb.s-fints-pt-dkb.de/fints30` |
| **ING-DiBa** | `50010517` | `https://fints.ing-diba.de/fints/` |
| **Volksbanken / Raiffeisenbanken (Atruvia)** | *Varies by city* | `https://fints1.atruvia.de/cgi-bin/hbciservlet` |
| **Meine Bank (Raiffeisenbank im Hochtaunus)** | `50061741` | `https://fints1.atruvia.de/cgi-bin/hbciservlet` |
| **GLS Bank** | `43060967` | `https://fints1.atruvia.de/cgi-bin/hbciservlet` |
| **Sparda-Banken** | *Varies by region* | `https://fints.sparda.de/cgi-bin/hbciservlet` |
| **PSD Banken** | *Varies by region* | `https://fints1.atruvia.de/cgi-bin/hbciservlet` |
| **Deutsche Bank** | `10070000` | `https://fints.deutsche-bank.de/fints` |
| **Norisbank** | `10077777` | `https://fints.norisbank.de/fints` |
| **Postbank** | `10010010` | `https://fints.postbank.de/fints/` |
| **Commerzbank** | `10040000` | `https://fints1.commerzbank.de/fints` |
| **Consorsbank** | `76030080` | `https://brokerage-hbci.consorsbank.de/hbci` |
| **Targobank** | `30020900` | `https://fints.targobank.de/fints` |
| **Triodos Bank** | `50031000` | `https://fints1.atruvia.de/cgi-bin/hbciservlet` |

*For additional regional BLZ/URLs, see [FinTS.org](https://www.fints.org/de/) or select your bank directly in the Home Assistant setup flow (powered by the live AqBanking directory).*

### 2. PSD2 / Open Banking (Enable Banking)

Supports **2,500+ European banks & neobanks** via official PSD2 APIs (browse the full live list in the Home Assistant setup flow or at [Enable Banking](https://enablebanking.com/)):

| Institution | Country | Typical Use Case |
|---|---|---|
| **Revolut** | `DE` / `LT` / EU | Multi-currency checking & pockets |
| **N26** | `DE` / EU | Checking & Spaces |
| **C24 Bank** | `DE` | Checking & Pockets |
| **Trade Republic** | `DE` | Cash / Clearing & Tagesgeld |
| **Wise** | `BE` / EU | Multi-currency accounts |
| **Bunq** | `NL` / DE | Checking & Savings |
| **Openbank** | `DE` / `ES` | Checking & Savings |
| **Vivid Money** | `DE` | Checking & Pockets |
| **Santander / Klarna / ING / DKB / Sparkasse** | EU | PSD2 fallback when FinTS is unavailable |

### ⚖️ `ha-fints` vs. `ha-traderepublic`

For **Trade Republic**, we recommend using **[FaserF/ha-traderepublic](https://github.com/FaserF/ha-traderepublic)** alongside `ha-fints` — `ha-fints` automatically discovers `ha-traderepublic` in Home Assistant and merges your depot into the Wealth & Portfolio Hub.

| Feature | `ha-fints` (via Enable Banking PSD2) | `ha-traderepublic` |
|---|---|---|
| **Scope** | Multi-bank (1,200+ FinTS + 2,500+ PSD2 banks) | Trade Republic dedicated |
| **Trade Republic Cash & ECB Interest** | Yes | Yes |
| **Trade Republic Depot (ETFs, Stocks, Crypto)** | No (PSD2 covers cash only) | **Yes** (ISIN, pieces, buy-in, PnL) |
| **Savings Plans & Exemption Order** | No | **Yes** |
| **Cashflow, Budgets & Wealth Hub** | **Yes** (auto-discovers `ha-traderepublic`) | Basic |

---

<!-- ha-marketplace:exclude-start -->
## 📦 Installation

### Via Home Assistant Marketplace (fka HACS) (Recommended)

1. Open **Home Assistant Marketplace (fka HACS)** in your Home Assistant dashboard.
2. Select **Integrations** > **Custom Repositories**.
3. Add `https://github.com/FaserF/ha-finance-hub` with category **Integration**.
4. Click **Download**, then restart Home Assistant.

### Manual Installation

1. Download `finance_hub.zip` from the [Latest Release](https://github.com/FaserF/ha-finance-hub/releases).
2. Extract the archive into your `custom_components/finance_hub` directory:

   ```text
   config/
   └── custom_components/
       └── fints/
           ├── __init__.py
           ├── manifest.json
           └── ...
   ```

3. Restart Home Assistant.

---
<!-- ha-marketplace:exclude-end -->

## ⚙️ Configuration

1. In Home Assistant, navigate to **Settings** > **Devices & Services** > **Add Integration**.
2. Search for **FinTS & Open Banking (PSD2)** and select your connection type (`FinTS 3.0 / HBCI` or `PSD2 / Open Banking (Enable Banking)`).

### FinTS 3.0 / HBCI

Where to find each required field:

- **Bank Code (BLZ)**: Your bank's 8-digit German Bankleitzahl (digits 5–12 of your IBAN, e.g., `50010517` for ING).
- **FinTS Server URL**: Automatically pre-filled when picking your bank in the setup flow, or copy from the [Supported Banks](#-supported-banks) table / [FinTS.org](https://www.fints.org/de/).
- **Login / Username**: Your online banking username, *Legitimations-ID* (Sparkasse), or *VR-NetKey* / *Alias* (Volksbank) — typically **not** your IBAN or account number.
- **PIN**: Your regular online banking PIN / password (for ING, the 5-digit PIN; ensure FinTS/HBCI is enabled in your bank's security settings if applicable).
- **Customer ID (Optional)**: Leave blank for most banks (ING, DKB, Commerzbank). Only fill in if your bank explicitly separates login ID and *Kunden-ID*.
- **Product ID (Optional)**: Pre-filled with the registered open-source FinTS Product ID — keep the default unless you registered your own.
- **First Sync & 2FA / TAN**: If your bank requests PSD2 confirmation on the first sync, approve it in your banking app; the `Bank Connection` entity shows `tan_challenge_required: true` until confirmed.

### PSD2 / Open Banking (Enable Banking)

For banks without FinTS (e.g. Revolut, N26, C24, Wise, Openbank), select **PSD2 / Open Banking (Enable Banking)** during setup:

1. Create a free developer application and RSA private key at Enable Banking — see the detailed step-by-step setup guide in **[SurfHost/ha-enablebanking](https://github.com/SurfHost/ha-enablebanking#setup)** (Application ID `kid`, RSA PEM key, and Redirect URL).
2. Enter your **Application ID**, **RSA Private Key (PEM)**, **Country**, and **Redirect URL**, then pick your bank from the list.
3. Open the generated consent URL, authorize access in your bank app/browser, and paste the returned callback URL (or `code`) to complete setup.

### Options Flow

Select **Configure** on the integration card to adjust:

- **Update Interval**: Polling frequency in seconds (default: `14400` / 4 hours, minimum `1800` / 30 minutes). *Note: Banks enforce strict rate limits to prevent automated credential abuse.*
- **TAN Medium**: Mobile device name for multi-device push TAN setups.
- **Auto-Discover Brokers**: Toggle automatic aggregation from `traderepublic` and `trading212`, and select which FinTS bank entries feed the central **Wealth & Portfolio Hub** device.
- **Inflation Rate**: Defaults to `auto` (fetched weekly from the official ECB Germany HICP API with local caching), or `manual` with a custom annual rate (%).
- **Fetch Account Transactions**: Toggle whether account transactions are fetched automatically (`false` by default to conserve FinTS/PSD2 rate limits).
- **MariaDB Persistence**: Optional automatic sync to the Home Assistant `core_mariadb` addon (`fints_wealth` database) for long-term snapshots, transactions, positions, budgets, and rules.
- **Granular Entities**: Optional per-position sensors (disabled by default).

---

## 📊 Entities

All entities are grouped under either your **FinTS Bank / Account** devices or the central **Wealth & Portfolio Hub** device. Click any section below to expand the full entity & attribute reference.

<details>
<summary>🏦 <strong>Per-Bank &amp; Account Entities</strong> (Sensors, Consolidated Binary Sensor &amp; Button)</summary>

| Entity | Platform | Description | State / Unit | Key Attributes |
|---|---|---|---|---|
| **Bank Connection** | `binary_sensor` | Consolidated bank gateway health &amp; 2FA status (`on` = healthy, `off` = error or TAN pending) | `connectivity` | `bank_name`, `bank_code`, `active_tan_method`, `available_tan_mechanisms`, `tan_challenge_required`, `tan_action_required`, `last_update` |
| **Total Bank Balance** | `sensor` | Cumulative liquid balance across all cash accounts at this bank | `EUR` (`total`) | `account_count`, `bank_code`, `bank_name`, `last_update` |
| **Total Depot Value** | `sensor` | Cumulative securities value across all depots at this bank | `EUR` (`total`) | `depot_count`, `bank_name`, `last_update` |
| **Bank Net Worth** | `sensor` | Combined liquid cash + securities at this bank | `EUR` (`total`) | `total_balance`, `total_holdings`, `bank_name` |
| **Account Balance (`<product> <masked_iban>`)** | `sensor` | Individual checking, savings, or clearing account balance | `EUR` (`total`) | `iban`, `bic`, `account_number`, `subaccount`, `bank_code`, `product_name`, `owner_name`, `status`, `credit_limit`, `available_amount`, `transaction_count`, `scheduled_debits_count`, `scheduled_debits` |
| **Last Transaction (`<product> <masked_iban>`)** | `sensor` | Amount of the most recent booking on the account | `EUR` (`measurement`) | `iban`, `date`, `purpose`, `applicant_name`, `currency` |
| **Depot Holdings (`<product> <masked_iban>`)** | `sensor` | Individual depot valuation and per-holding breakdown | `EUR` (`total`) | `account`, `bank_name`, `owner_name`, `product_name`, `holdings_count`, `holdings` (list of ISIN, name, pieces, market_value, acquisition_price, profit_loss, profit_loss_percent) |
| **Sync Bank Data** | `button` | Triggers an immediate FinTS refresh for this bank entry | — | — |

</details>

<details>
<summary>📈 <strong>Wealth &amp; Portfolio Hub — Core Entities</strong> (Enabled by default)</summary>

| Entity | Description | State / Unit | Key Attributes |
|---|---|---|---|
| **Aggregated Net Worth** | Combined net worth across all FinTS banks, discovered brokers (`traderepublic`, `trading212`), and manual accounts | `EUR` (`total`) | `by_broker`, `external_brokers`, `etfs_total`, `stocks_total`, `crypto_total`, `total_cash`, `total_depot`, `daily_history_30d` |
| **Total Cash &amp; Savings** | Combined liquid cash categorized into Girokonto, Tagesgeld, Festgeld, and Verrechnungskonto with ECB/account interest | `EUR` (`total`) | `girokonto_total`, `tagesgeld_total`, `festgeld_total`, `verrechnungskonto_total`, `ecb_deposit_rate`, `expected_annual_interest`, `expected_monthly_interest`, `weighted_cash_interest_rate`, `real_cash_yield_percent`, `cash_accounts`, `external_brokers`, `manual_accounts` |
| **Projected Annual Interest** | Estimated yearly interest income across all liquid accounts (auto-links Trade Republic to ECB Deposit Facility Rate) | `EUR` (`total`) | `expected_monthly_interest`, `weighted_cash_interest_rate`, `real_cash_yield_percent`, `ecb_deposit_rate` |
| **Aggregated Depot Value** | Combined securities value across all FinTS and external depots | `EUR` (`total`) | `by_broker`, `total_invested`, `unrealized_pnl`, `unrealized_pnl_percent`, `positions_count` |
| **ETFs Total Value** | Total market value of all ETF positions | `EUR` (`total`) | `positions` (normalized ETF holdings list) |
| **Stocks Total Value** | Total market value of all single-stock positions | `EUR` (`total`) | `positions` (normalized stock holdings list) |
| **Crypto Total Value** | Total market value of all crypto positions | `EUR` (`total`) | `positions` (normalized crypto holdings list) |
| **Income (30d)** | Rolling 30-day income (internal transfers between own accounts/brokers excluded) | `EUR` (`total`) | `window`, `current_month_income`, `excluded_internal_transfers` |
| **Expenses (30d)** | Rolling 30-day expenses (internal transfers excluded) | `EUR` (`total`) | `window`, `current_month_expenses`, `by_category`, `excluded_internal_transfers`, `recent_transactions` |
| **Net Cashflow (30d)** | Rolling 30-day net cashflow (`Income - Expenses`) | `EUR` (`total`) | — |
| **Savings Rate (30d)** | Rolling 30-day savings rate `(Income - Expenses) / Income * 100` | `%` (`measurement`) | — |
| **Top Stock** | Best-performing stock by unrealized return (`Name (+X.XX%)`) | text | `name`, `isin`, `broker`, `market_value`, `profit_loss`, `profit_loss_percent`, `top_5` |
| **Flop Stock** | Worst-performing stock by unrealized return (`Name (-X.XX%)`) | text | `name`, `isin`, `broker`, `market_value`, `profit_loss`, `profit_loss_percent`, `flop_5` |

</details>

<details>
<summary>🧰 <strong>Wealth &amp; Portfolio Hub — Optional / Niche Entities</strong> (Disabled by default; enable in HA Entity Registry)</summary>

| Entity | Description | State / Unit | Key Attributes |
|---|---|---|---|
| **Inflation-Adjusted Net Worth** | Real purchasing power of your net worth adjusted by ECB Germany HICP inflation (auto) or manual rate | `EUR` (`total`) | `inflation_rate`, `inflation_source` |
| **Budget Remaining** | Total remaining monthly budget across all categories configured via `fints.set_budget` (`Total Limit - Total Spent`) | `EUR` (`total`) | `limit` (total monthly limit), `spent` (total spent this month across budgeted categories), `buckets` (per-category `{limit, spent, remaining, percent_used}` breakdown) |
| **Subscriptions Monthly Cost** | Estimated total monthly cost of automatically detected recurring subscriptions | `EUR` (`total`) | `count`, `subscriptions` (merchant, cadence, monthly_cost, last_date) |
| **Tracked Transactions Count** | Total number of deduplicated transactions stored across all accounts | count (`measurement`) | `window_count` (transactions in last 30 days) |
| **Granular Position Sensors** *(Opt-in in Options Flow)* | One `EUR` sensor per individual ETF, stock, or crypto position (`enable_granular_entities`) | `EUR` (`total`) | `isin`, `ticker`, `name`, `broker`, `asset_class`, `quantity`, `current_price`, `market_value`, `invested`, `profit_loss`, `profit_loss_percent` |

</details>

---

## 🧱 Services

### `finance_hub.sync`

Triggers an immediate data refresh.

```yaml
action: finance_hub.sync
data:
  entry_id: "01JABCDEF1234567" # Optional: omit to sync all accounts
```

### `fints.get_transactions`

Retrieves a structured list of bank transactions. Supports returning response data for automations and scripts.

```yaml
action: fints.get_transactions
data:
  iban: "DE89370501980000012345"
  start_date: "2026-01-01"
  end_date: "2026-01-31"
  limit: 20
response_variable: recent_bookings
```

### `fints.get_holdings`

Retrieves investment securities holdings for a depot account.

```yaml
action: fints.get_holdings
data:
  account: "1234567890" # Depot account number or IBAN
response_variable: portfolio
```

### `fints.import_transactions`

Imports historical transactions from CSV (`ing_csv`, `revolut_csv`, `generic_csv`) or `json` into persistent `.storage/` with automatic deduplication.

### `fints.upsert_manual_account`

Creates or updates a manual external account (e.g., Revolut, cash, private loan) so it is included in aggregated net worth and internal-transfer deduplication.

### `fints.set_category_rule`, `fints.set_budget`, `fints.set_asset_override`

Configure custom transaction categorization rules, monthly category budgets, and security asset-class overrides (`etf`, `stock`, `crypto`, `other`).

---

## 🔒 Security & Privacy

Because this integration handles sensitive banking and brokerage credentials, we document all security properties, storage mechanics, external connections, and known concerns **transparently without omissions**.

- **Storage Reality**: Home Assistant stores config entries (`.storage/core.config_entries`) and history/cache files as **unencrypted plaintext JSON** on disk. Protect your HA host with full-disk encryption, MFA, and encrypted backups.
- **Network Transparency**: FinTS 3.0 connects directly via enforced `https://` to your bank. PSD2 Open Banking routes through **Enable Banking** (a licensed PSD2 intermediary) using short-lived 5-minute RS256 JWTs. Optional Portfolio X-Ray queries held ISINs on `justetf.com`.
- **Hardening & Redaction**: Diagnostics scrub all provider secrets (PINs, API keys, private keys, tokens, passwords). IBANs and account numbers are masked (`DE89 **** **** **** **12 34`) in entity attributes and logs. Live order actions require explicit `confirm_live: true`.

👉 **Read the full, transparent security assessment, data-flow matrix, threat model, and hardening checklist in [SECURITY.md](SECURITY.md).**

---

## 🤖 Automation Examples

### Alert on Large Expense

```yaml
alias: "FinTS: Alert on Large Outgoing Transaction"
trigger:
  - platform: numeric_state
    entity_id: sensor.last_transaction_de89_1234
    below: -200
action:
  - action: notify.persistent_notification
    data:
      title: "Bank Alert: Large Expense"
      message: >
        An expense of {{ states('sensor.last_transaction_de89_1234') }} EUR was booked.
        Applicant: {{ state_attr('sensor.last_transaction_de89_1234', 'applicant_name') }}
        Purpose: {{ state_attr('sensor.last_transaction_de89_1234', 'purpose') }}
```

### Alert when Two-Step TAN Confirmation is Required

```yaml
alias: "FinTS: TAN Challenge Pending"
trigger:
  - platform: state
    entity_id: binary_sensor.tan_challenge_required
    to: "on"
action:
  - action: notify.mobile_app_phone
    data:
      title: "Bank Approval Needed"
      message: "Your bank has requested two-factor TAN approval. Please open your banking app to authenticate."
```

---

## 🛠️ Troubleshooting

- **Rate Limiting / Account Lockout**: FinTS queries should not be run too frequently (never below 30 minutes). Banks automatically lock online access if polled too often.
- **SCA / 90-Day PSD2 Reauthorization**: Under European PSD2 regulations, banks require strong customer authentication (TAN challenge) at least once every 90 days. When this occurs, `binary_sensor.tan_challenge_required` turns `on`.
- **Diagnostics**: Export diagnostic logs via **Settings** > **Devices** > **FinTS** > **Download Diagnostics**. All sensitive credentials are automatically redacted.

---

## 🔌 Recommended Hardware & Ecosystem Links

---

## 🙏 Credits & Acknowledgements

- **[SurfHost/ha-enablebanking](https://github.com/SurfHost/ha-enablebanking)** — Basis and inspiration for the PSD2 / Open Banking (Enable Banking) integration, RS256 JWT authentication, ASPSP consent flow, and `ITAV > CLBD` balance priority logic.

| Device / Service | Integration Use Case | Link |
| :--- | :--- | :--- |
| **Trade Republic (Interest & Fee-free ETF Savings Plans)** | Compatible with Home Assistant portfolio & cashflow sensors | [Official Device Page →](https://fabiseitz.de/go/tr) |
| **Finanzfluss Copilot Dashboard** | Automated account, portfolio & tax-allowance synchronization | [Official Device Page →](https://fabiseitz.de/go/finanzfluss) |
