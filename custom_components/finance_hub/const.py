"""Constants for the FinTS Banking integration."""

from __future__ import annotations

DOMAIN = "finance_hub"

# Configuration keys
CONF_BANK_CODE = "bank_code"
CONF_BLZ = "blz"
CONF_LOGIN = "login"
CONF_PIN = "pin"
CONF_SERVER = "server"
CONF_CUSTOMER_ID = "customer_id"
CONF_PRODUCT_ID = "product_id"
CONF_TAN_MEDIUM = "tan_medium"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_TRANSACTION_DAYS = "transaction_days"
CONF_FETCH_TRANSACTIONS = "fetch_transactions"
CONF_INCLUDE_HOLDINGS = "include_holdings"

# Connection type & Enable Banking (PSD2 / Open Banking)
CONF_CONNECTION_TYPE = "connection_type"
CONNECTION_TYPE_FINTS = "fints"
CONNECTION_TYPE_ENABLE_BANKING = "enable_banking"
CONNECTION_TYPE_HUB = "hub"
CONNECTION_TYPE_TR_NATIVE = "native_traderepublic"
CONF_EB_APP_ID = "eb_app_id"
CONF_EB_PRIVATE_KEY = "eb_private_key"
CONF_EB_COUNTRY = "eb_country"
CONF_EB_ASPSP_NAME = "eb_aspsp_name"
CONF_EB_SESSION_ID = "eb_session_id"
CONF_EB_VALID_UNTIL = "eb_valid_until"
CONF_EB_REDIRECT_URL = "eb_redirect_url"
CONF_DISCOVER_TRADEREPUBLIC = "discover_traderepublic"
CONF_DISCOVER_TRADING212 = "discover_trading212"
CONF_INCLUDE_PAPER_TRADING = "include_paper_trading"
CONF_INFLATION_MODE = "inflation_mode"
CONF_INFLATION_RATE = "inflation_rate"
CONF_ENABLE_GRANULAR_ENTITIES = "enable_granular_entities"
CONF_MARIADB_ENABLED = "mariadb_enabled"
CONF_MARIADB_HOST = "mariadb_host"
CONF_MARIADB_PORT = "mariadb_port"
CONF_MARIADB_DATABASE = "mariadb_database"
CONF_MARIADB_USER = "mariadb_user"
CONF_MARIADB_PASSWORD = "mariadb_password"
CONF_RETENTION_DAYS = "retention_days"
CONF_MACRO_SCAN_INTERVAL_DAYS = "macro_scan_interval_days"
CONF_DESTATIS_API_TOKEN = "destatis_api_token"
CONF_FF_BACKFILL_ENABLED = "ff_backfill_enabled"
CONF_AMORTIZE_ANNUAL_IN_STATS = "amortize_annual_in_stats"
CONF_UI_URL = "ui_url"

# Defaults
DEFAULT_PRODUCT_ID = "9FA6681DEC0E304684CCAC800"
DEFAULT_SCAN_INTERVAL = 14400  # 4 hours default
DEFAULT_PSD2_SCAN_INTERVAL = 21600  # 6 hours default (4x/day PSD2 limit)
MIN_SCAN_INTERVAL = 1800  # 30 minutes minimum
MIN_PSD2_SCAN_INTERVAL = 21600  # 6 hours minimum (4x/day PSD2 unattended quota)
DEFAULT_TRANSACTION_DAYS = 90  # 90 days of transactions (PSD2 SCA-exempt window)
DEFAULT_FETCH_TRANSACTIONS = False
DEFAULT_INCLUDE_PAPER_TRADING = False
DEFAULT_PSD2_FETCH_TRANSACTIONS = True
DEFAULT_INFLATION_MODE = "auto"
DEFAULT_INFLATION_RATE = 2.2
DEFAULT_MARIADB_HOST = "core-mariadb"
DEFAULT_MARIADB_PORT = 3306
DEFAULT_MARIADB_DATABASE = "fints_wealth"
DEFAULT_MARIADB_USER = "fints"
DEFAULT_RETENTION_DAYS = 0  # 0 = unlimited when MariaDB is enabled
DEFAULT_MACRO_SCAN_INTERVAL_DAYS = 7

# Entity attributes
ATTR_ACCOUNT = "account"
ATTR_ACCOUNT_TYPE = "account_type"
ATTR_BANK = "bank"
ATTR_BANK_NAME = "bank_name"
ATTR_IBAN = "iban"
ATTR_BIC = "bic"
ATTR_ACCOUNT_NUMBER = "account_number"
ATTR_SUBACCOUNT = "subaccount"
ATTR_BANK_CODE = "bank_code"
ATTR_CURRENCY = "currency"
ATTR_BALANCE_DATE = "balance_date"
ATTR_CREDIT_LIMIT = "credit_limit"
ATTR_AVAILABLE_AMOUNT = "available_amount"
ATTR_TRANSACTIONS = "transactions"
ATTR_TRANSACTION_COUNT = "transaction_count"
ATTR_AMOUNT = "amount"
ATTR_DATE = "date"
ATTR_PURPOSE = "purpose"
ATTR_APPLICANT_NAME = "applicant_name"
ATTR_LAST_UPDATE = "last_update"
ATTR_ACCOUNTS = "accounts"
ATTR_TOTAL_BALANCE = "total_balance"
ATTR_TOTAL_HOLDINGS = "total_holdings"
ATTR_NET_WORTH = "net_worth"
ATTR_HOLDINGS = "holdings"
ATTR_HOLDINGS_COUNT = "holdings_count"
ATTR_ISIN = "isin"
ATTR_PIECES = "pieces"
ATTR_MARKET_VALUE = "market_value"
ATTR_ACQUISITION_PRICE = "acquisition_price"
ATTR_PROFIT_LOSS = "profit_loss"
ATTR_PROFIT_LOSS_PCT = "profit_loss_percent"
ATTR_VALUATION_DATE = "valuation_date"
ATTR_OWNER_NAME = "owner_name"
ATTR_PRODUCT_NAME = "product_name"
ATTR_ACTIVE_TAN_MECHANISM = "active_tan_mechanism"
ATTR_AVAILABLE_TAN_MECHANISMS = "available_tan_mechanisms"
ATTR_SCHEDULED_DEBITS = "scheduled_debits"
ATTR_SCHEDULED_DEBITS_COUNT = "scheduled_debits_count"
ATTR_STATUS = "status"

# Services
SERVICE_SYNC = "sync"
SERVICE_GET_TRANSACTIONS = "get_transactions"
SERVICE_GET_HOLDINGS = "get_holdings"
SERVICE_GET_STATEMENTS = "get_statements"
SERVICE_GET_STATUS_PROTOCOL = "get_status_protocol"
SERVICE_IMPORT_TRANSACTIONS = "import_transactions"
SERVICE_UPSERT_MANUAL_ACCOUNT = "upsert_manual_account"
SERVICE_SET_CATEGORY_RULE = "set_category_rule"
SERVICE_SET_BUDGET = "set_budget"
SERVICE_SET_ASSET_OVERRIDE = "set_asset_override"
SERVICE_SYNC_PAPERLESS = "sync_paperless"
SERVICE_GENERATE_AI_INSIGHTS = "generate_ai_insights"

# Optional native HA AI (ha-omniroute / conversation / ai_task) settings
CONF_AI_ENABLED = "ai_enabled"
CONF_AI_ENTITY_ID = "ai_entity_id"
CONF_AI_DOC_MATCHING = "ai_doc_matching_enabled"
CONF_AI_FORECAST = "ai_forecast_enabled"
CONF_AI_YOY_REVIEW = "ai_yoy_review_enabled"
CONF_AI_CATEGORIZATION = "ai_categorization_enabled"
CONF_AI_REFRESH_HOURS = "ai_refresh_hours"
CONF_AI_NOTIFY_SERVICE = "ai_notify_service"
CONF_PAPERLESS_PENDING_MAX_AGE_DAYS = "paperless_pending_max_age_days"
DEFAULT_AI_REFRESH_HOURS = 24
DEFAULT_PAPERLESS_PENDING_MAX_AGE_DAYS = 0

# Trade Republic Native API keys & defaults
CONF_TR_PHONE_NUMBER = "phone_number"
CONF_TR_SESSION_TOKEN = "session_token"
CONF_TR_REFRESH_TOKEN = "refresh_token"
CONF_TR_DEVICE_ID = "device_id"
CONF_TR_INTEREST_RATE = "interest_rate"
CONF_TR_KEEPALIVE_INTERVAL = "tr_keepalive_interval"
CONF_TR_WS_KEEPALIVE = "tr_ws_keepalive"
CONF_TR_ADDON_URL = "tr_addon_url"
CONF_TR_ADDON_TOKEN = "tr_addon_token"
CONF_TR_AUTH_MODE = "tr_auth_mode"
CONF_TR_ADDON_HOST = "tr_addon_host"
CONF_TR_ADDON_PORT = "tr_addon_port"
CONF_MIGRATED_FROM = "migrated_from_entry_id"
TR_AUTH_MODE_ADDON = "addon"
TR_AUTH_MODE_NATIVE = "native"
TR_AUTH_MODE_MANUAL = "manual"
DEFAULT_TR_AUTH_MODE = TR_AUTH_MODE_ADDON
DEFAULT_TR_ADDON_HOST = "127.0.0.1"
DEFAULT_TR_ADDON_PORT = 8095
try:
    from faserf_ha_templates.addon_discovery import (  # type: ignore[import-not-found]
        build_addon_candidate_hosts as _build_addon_candidate_hosts,
    )
    from faserf_ha_templates.addon_discovery import (  # type: ignore[import-not-found]
        build_addon_slugs as _build_addon_slugs,
    )
except ImportError:
    from .addon_discovery import (
        build_addon_candidate_hosts as _build_addon_candidate_hosts,
    )
    from .addon_discovery import (
        build_addon_slugs as _build_addon_slugs,
    )

TR_ADDON_SLUG_BASE = "traderepublic"
TR_ADDON_SLUGS = _build_addon_slugs(TR_ADDON_SLUG_BASE)
TR_ADDON_CONTAINER_HOSTS = tuple(
    _build_addon_candidate_hosts(TR_ADDON_SLUG_BASE, include_loopback=True)
)
DEFAULT_TR_SCAN_INTERVAL = 900
MIN_TR_SCAN_INTERVAL = 600
DEFAULT_TR_KEEPALIVE_INTERVAL = 180
MIN_TR_KEEPALIVE_INTERVAL = 60
MAX_TR_KEEPALIVE_INTERVAL = 300
DEFAULT_TR_WS_KEEPALIVE = True
TR_STARTUP_CACHE_GRACE_SECONDS = 300
DEFAULT_TR_INTEREST_RATE = 2.25

# Standalone PWA & flexible auth modes
CONF_PWA_AUTH_MODE = "pwa_auth_mode"
CONF_PWA_ALLOWED_GROUPS = "pwa_allowed_groups"
PWA_AUTH_INGRESS_ONLY = "ingress_only"
PWA_AUTH_OIDC = "oidc"
PWA_AUTH_NONE = "none"
DEFAULT_PWA_AUTH_MODE = PWA_AUTH_INGRESS_ONLY
DEFAULT_PWA_ALLOWED_GROUPS = "owner,admin"

# Native Yahoo Finance watchlist & opt-in MCP server
CONF_YAHOO_WATCHLIST_SYMBOLS = "yahoo_watchlist_symbols"
CONF_MCP_ENABLED = "mcp_enabled"
CONF_MCP_API_TOKEN = "mcp_api_token"
CONF_MCP_READ_ONLY = "mcp_read_only"
CONF_MCP_ALLOW_TRADING = "mcp_allow_trading"

# Optional Mail Hub invoice/order email data source
CONF_MAIL_HUB_ENABLED = "mail_hub_enabled"
