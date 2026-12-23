# Finance Hub MCP Server (`/api/finance_hub/mcp`)

`ha-finance-hub` exposes an **opt-in** stateless Streamable HTTP MCP server (`faserf-ha-templates`, JSON-RPC 2.0) unifying banking, portfolio, native Yahoo Finance market data, and gated Trading 212 order execution.

## Configuration (Opt-In)

Open **Settings → Devices & Services → Finance Hub → Configure**:

| Option | Default | Description |
| :--- | :--- | :--- |
| `mcp_enabled` | `false` | Enables `/api/finance_hub/mcp` (HTTP `404` when disabled). |
| `mcp_api_token` | `""` | Dedicated Bearer / `?token=` secret (auto-generated when enabled if blank). |
| `mcp_read_only` | `false` | Hides and blocks all mutating tools. |
| `mcp_allow_trading` | `false` | Opt-in gate required for Trading 212 real-money order placement/cancellation. |
| `yahoo_watchlist_symbols` | `""` | Comma-separated Yahoo symbols polled every 15 min as HA sensors (replaces `yahoofinance`). |

## Tools

- **Portfolio**: `finance_get_net_worth`, `finance_get_accounts`, `finance_get_portfolio_holdings`, `finance_get_portfolio_xray`, `finance_get_dividends`
- **Banking & Analytics**: `finance_get_transactions`, `finance_get_cashflow_summary`, `finance_get_recurring_payments`, `finance_get_ai_insights`, `finance_trigger_sync`, `finance_upsert_manual_account`
- **Yahoo Market Data**: `finance_get_quote`, `finance_search_ticker`, `finance_get_historical_data`, `finance_get_market_overview`
- **Trading 212 Orders**: `finance_t212_get_orders` (read-only), plus gated `finance_t212_place_market_order`, `finance_t212_place_limit_order`, `finance_t212_cancel_order` (`confirm_live=true` required on live accounts)
