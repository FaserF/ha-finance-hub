# Panel, Dashboard & Standalone PWA

## Sidebar Panel (`<finance-hub-panel>`)

Four primary navigation tabs plus the **System / More** dock built on `@faserf/ha-ui` and `@faserf/tokens`:

1. **Overview** — greeting header, live status pill, briefing strip, net worth KPI, allocation donut, and Safe-to-Spend gauge.
2. **Banking** — cash accounts, depots, hidden-account toggle, filtered drill-down per account/depot, and **Review** sub-tab.
3. **Portfolio** — accessible sortable holdings table, asset-class overrides, X-Ray breakdown, dividend calendar, and searchable bookings.
4. **Cashflow** — monthly income/expenses/savings rate, paired bar chart, category rules, budget buckets, transaction review toggles, **Contracts & Insurances**, **Life Areas**, and **Tax** sub-tabs.
5. **System / More** — **MoneyManager** (Haushaltsbuch budgets, recurring rules, dry-run/live import banner, TSV export), **Interest & Macro**, **Goals & Plan**, **Connections** (TR add-on status, QR/Push/Cookie login), and **Settings** (HA config/MariaDB test, Manual Accounts CRUD incl. IBAN/interest rate/real estate/delete, CSV/JSON/MT940 import, About & Help).

## Lovelace Dashboard Cards

- `custom:finance-hub-net-worth-card`
- `custom:finance-hub-allocation-card`
- `custom:finance-hub-cashflow-card`
- `custom:finance-hub-sync-badge`
- Portfolio dashboard strategies (`custom:finance-hub` and `custom:finance-hub-portfolio-dashboard`)

## Standalone PWA

Accessible via `/api/finance_hub/pwa/` with service worker updates via `@faserf/pwa-core` (`/api/finance_hub/static/pwa/sw.js`), localized offline banner, and clear session error feedback.
