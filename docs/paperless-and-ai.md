# Paperless-ngx & AI Insights

## Paperless-ngx Reconciliation

Call `finance_hub.sync_paperless` with your Paperless URL and API token to ingest invoices and payslips, link them to matching bank transactions, and track open pending entries.

When `ai_entity_id` is passed (or configured in options), unmatched invoices with close amount candidates fall back to `async_ai_match_document()` using your Home Assistant AI entity.

## Grocery Receipt Ingestion

Use `finance_hub.ingest_receipt` to record structured grocery/store receipts into the local transaction history and budget breakdown.

## AI Financial Insights

Call `finance_hub.generate_ai_insights` to compute forecasts, YoY comparisons, and spending anomalies. Results persist in `history_store` and are exposed via `finance_get_ai_insights` (MCP) and the AI Insights sensor.

## Home Assistant LLM API

Finance & Banking Hub registers a ref-counted, read-only LLM API (`Finance & Banking Hub`) exposing:

- `finance_hub_get_net_worth`
- `finance_hub_get_cashflow_summary`
- `finance_hub_get_accounts`
- `finance_hub_get_portfolio_holdings`
- `finance_hub_get_budgets`
