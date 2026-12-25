# Services Reference

All 29 actions under domain `finance_hub`:

## Sync & Data

- `finance_hub.sync` — trigger immediate provider refresh and hub recompute
- `finance_hub.get_transactions` — query stored transactions
- `finance_hub.get_holdings` — query consolidated positions
- `finance_hub.get_statements` — retrieve account statements
- `finance_hub.get_status_protocol` — inspect provider sync status log
- `finance_hub.import_transactions` — import CSV/MT940 transactions
- `finance_hub.sync_paperless` — reconcile Paperless-ngx invoices (with optional AI fallback)
- `finance_hub.ingest_receipt` — ingest grocery/store receipts
- `finance_hub.review_quarantine` — approve or discard quarantined entries

## Budgeting, Rules & Accounts

- `finance_hub.set_budget` — set monthly category budget
- `finance_hub.recompute_auto_budgets` — recalculate automatic budgets
- `finance_hub.set_category_rule` — define merchant/purpose categorization rule
- `finance_hub.set_asset_override` — override a position's asset class
- `finance_hub.set_exclusion` — exclude an account or transaction from analytics
- `finance_hub.upsert_manual_account` — create or update a manual account
- `finance_hub.generate_ai_insights` — generate forecast/anomaly insights

## Market & Trading (Opt-In Gated)

- **Yahoo Finance:** `yahoo_get_quote`, `yahoo_search_ticker`, `yahoo_get_historical_data`, `yahoo_get_market_overview`
- **Trading 212:** `trading212_get_orders`, `trading212_get_dividends`, `trading212_place_market_order`, `trading212_place_limit_order`, `trading212_cancel_order`, `trading212_cancel_all_orders`
- **Alpaca:** `alpaca_place_order`, `alpaca_cancel_order`, `alpaca_close_position`
