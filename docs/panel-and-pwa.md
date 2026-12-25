# Panel, Dashboard & Standalone PWA

## Sidebar Panel (`<finance-hub-panel>`)

Six focused views built on `@faserf/ha-ui` and `@faserf/tokens`:

1. **Overview** — greeting header, live status pill, briefing strip, net worth KPI, allocation donut, and Safe-to-Spend gauge.
2. **Banking** — cash accounts, depots, and filtered drill-down per selected account or depot.
3. **Cashflow** — monthly income/expenses/savings rate, paired bar chart, category rules, budget buckets, and transaction review toggles.
4. **Portfolio** — accessible sortable holdings table, asset-class overrides, position tags, X-Ray breakdown, and dividend calendar.
5. **MoneyManager** — budget progress bars, recurring rules list with create/delete, transaction delete, dry-run/live import banner, and TSV export.
6. **More** — liquid account interest rates, Financial Goals CRUD, MariaDB connection test, Trade Republic companion add-on status, Manual Accounts CRUD, Settings (auto-loads config), and About/Help.

## Lovelace Dashboard Cards

- `custom:finance-hub-net-worth-card`
- `custom:finance-hub-allocation-card`
- `custom:finance-hub-cashflow-card`
- `custom:finance-hub-sync-badge`
- Portfolio dashboard strategy (`custom:finance-hub-portfolio-strategy`)

## Standalone PWA

Accessible via `/api/finance_hub/static/pwa/` with network-first service worker updates via `@faserf/pwa-core`, offline banner, and clear session error feedback.
