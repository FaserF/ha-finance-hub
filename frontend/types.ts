export interface HassLike {
  callWS<T = unknown>(msg: Record<string, unknown>): Promise<T>;
  callApi?<T = unknown>(method: string, path: string, data?: Record<string, unknown>): Promise<T>;
  callService?(
    domain: string,
    service: string,
    data?: Record<string, unknown>,
    target?: Record<string, unknown>,
  ): Promise<unknown>;
  states?: Record<string, { state: string; attributes: Record<string, unknown> }>;
  user?: { is_admin?: boolean; name?: string };
  locale?: { language?: string };
}

export interface SnapshotPoint {
  date: string;
  net_worth: number;
  total_cash?: number;
  total_depot?: number;
  etfs_total?: number | null;
  stocks_total?: number | null;
  crypto_total?: number | null;
  etc_total?: number | null;
  interpolated?: boolean;
  backfilled?: boolean;
  incomplete?: boolean;
  outlier_reason?: string;
  source?: string;
}

export interface TRStatus {
  entry_id: string;
  phone_number: string;
  has_session: boolean;
  has_refresh: boolean;
  session_ttl: number | null;
  refresh_ttl: number | null;
  keep_alive_ok: boolean;
  auth_mode?: string;
  addon_detected?: boolean;
  addon_url?: string;
  addon_logged_in?: boolean;
  exemption_total: number;
  exemption_used: number;
  savings_plans_count: number;
}

export interface PositionItem {
  id?: string;
  name?: string;
  display_name?: string;
  raw_name?: string;
  isin?: string;
  ticker?: string;
  broker?: string;
  asset_class?: string;
  quantity?: number;
  current_price?: number;
  market_value?: number;
  value?: number;
  invested?: number;
  profit_loss?: number;
  profit_loss_percent?: number;
  daily_pnl?: number;
  daily_pnl_percent?: number;
  gain_pct?: number;
  currency?: string;
  logo_url?: string;
}

export interface PortfolioHistoryPoint {
  date: string;
  total_depot: number;
  twror_pct: number;
  source?: string;
}

export interface CategoryStatsSummary {
  available_years: string[];
  by_year: Record<string, { expense: Record<string, number>; income: Record<string, number> }>;
  ytd: { expense: Record<string, number>; income: Record<string, number> };
  by_month: Record<string, { expense: Record<string, number>; income: Record<string, number> }>;
}

export interface PersonalBriefingItem {
  id: string;
  tone: "pos" | "warn" | "neg" | "info";
  key: string;
  target_tab?: string;
  params?: Record<string, string | number>;
}

export interface SafeToSpendConfig {
  salary_day?: number;
  monthly_income_override?: number | null;
  payday_cycle_enabled?: boolean;
}

export interface XRayDimensionItem {
  label: string;
  value: number;
  pct: number;
  positions?: Array<{ name?: string; isin?: string; value?: number }>;
}

export interface XRayData {
  enabled?: boolean;
  regions?: XRayDimensionItem[];
  countries?: XRayDimensionItem[];
  sectors?: XRayDimensionItem[];
  currencies?: XRayDimensionItem[];
  top_holdings?: Array<{ name: string; weight_pct: number; value?: number }>;
  weighted_ter?: number | null;
  by_depot?: Record<string, XRayData>;
  performance?: {
    cagr_pct?: number | null;
    twror_pct?: number | null;
    izf_pct?: number | null;
    volatility_pct?: number | null;
    volatility_1y_pct?: number | null;
    sharpe_ratio?: number | null;
    max_drawdown_pct?: number | null;
  };
  performance_risk?: {
    cagr_pct?: number | null;
    twror_pct?: number | null;
    volatility_1y_pct?: number | null;
    sharpe_ratio?: number | null;
    max_drawdown_pct?: number | null;
    return_30d_pct?: number | null;
    return_ytd_pct?: number | null;
  };
  [key: string]: unknown;
}

export interface BudgetBucket {
  limit: number;
  spent: number;
  remaining: number;
  percent_used: number;
}

export interface CashAccountItem {
  name: string;
  iban?: string;
  broker?: string;
  account_type?: string;
  account_category?: string;
  balance: number;
  currency?: string;
  interest_rate?: number | null;
  stale?: boolean;
}

export interface ManualAccountItem {
  id: string;
  name: string;
  balance: number;
  type: string;
  currency: string;
  iban?: string;
  interest_rate?: number | string | null;
  updated_at?: string;
}

export interface CopilotSnapshot {
  portfolio: {
    total_net_worth: number;
    total_cash: number;
    total_depot: number;
    etfs_total: number;
    stocks_total: number;
    crypto_total: number;
    etc_total?: number;
    total_invested?: number;
    unrealized_pnl?: number;
    unrealized_pnl_percent?: number;
    by_broker?: Record<string, number>;
    girokonto_total?: number;
    tagesgeld_total?: number;
    festgeld_total?: number;
    verrechnungskonto_total?: number;
    ecb_deposit_rate?: number;
    expected_annual_interest?: number;
    expected_monthly_interest?: number;
    weighted_cash_interest_rate?: number;
    real_cash_yield_percent?: number;
    inflation_rate?: number;
    inflation_adjusted_net_worth?: number;
    cash_accounts?: CashAccountItem[];
    depots_list?: Array<{ name: string; broker?: string; balance: number; kind?: string }>;
    konten_list?: Array<{ name: string; broker?: string; balance: number; category?: string; kind?: string }>;
    depots_group_total?: number;
    konten_group_total?: number;
    yield_by_range?: Record<string, { dividends_eur: number; interest_eur: number; realized_gains_eur: number; taxes_fees_eur: number }>;
    top_movers?: PositionItem[];
    flop_movers?: PositionItem[];
    all_positions?: PositionItem[];
    deduplicated_accounts?: string[];
  };
  portfolio_history?: PortfolioHistoryPoint[];
  analytics: {
    income_30d?: number;
    expenses_30d?: number;
    net_cashflow_30d?: number;
    savings_rate_30d?: number;
    monthly_savings_rate?: number;
    monthly_balance?: number;
    monthly_income?: number;
    monthly_expenses?: number;
    savings_rate_pct?: number;
    by_category?: Record<string, number>;
    categories?: Record<string, number>;
    category_stats?: CategoryStatsSummary;
    monthly_fixed_total?: number;
    subscriptions_monthly_cost?: number;
    upcoming_fixed_this_month?: number;
    excluded_internal_transfers?: number;
    monthly_series?: Array<{ month: string; income: number; expenses: number }>;
    cashflow_by_range?: Record<string, { income: number; expenses: number; net: number; savings_rate: number }>;
    multi_year_summary?: Array<{ year: string; income: number; expenses: number; balance: number; savings_rate: number; tx_count: number }>;
    recurring_rules?: Array<{ id: string; name: string; tx_type: string; amount: number; cadence: string; start_date: string; category: string; account: string }>;
    bookings?: {
      buys_count: number;
      sells_count: number;
      dividends_count: number;
      items: Array<{ id: string; date: string; name: string; purpose: string; kind: string; amount: number }>;
    };
    budget_buckets?: Record<string, BudgetBucket>;
    budgets?: Record<string, BudgetBucket>;
    subscriptions?: Array<{
      name?: string;
      merchant?: string;
      cadence?: string;
      category?: string;
      amount?: number;
      previous_amount?: number;
      monthly_cost?: number;
      last_date?: string;
      typical_day?: number;
      is_active?: boolean;
      already_charged_this_month?: boolean;
      amortized_monthly?: boolean;
      price_alert?: string;
      price_change_pct?: number;
    }>;
    price_hikes?: Array<Record<string, unknown>>;
  };
  xray: XRayData;
  personal_briefing?: PersonalBriefingItem[];
  safe_to_spend_config?: SafeToSpendConfig;
  plus?: {
    available_income?: {
      income_month: number;
      expected_income?: number;
      income_received?: number;
      expenses_month: number;
      upcoming_fixed_costs?: number;
      fixed_costs_monthly_total?: number;
      available_to_month_end: number;
      days_remaining: number;
      daily_budget: number;
      salary_day?: number;
      payday_cycle_enabled?: boolean;
      monthly_income_override?: number | null;
      income_source?: string;
    };
    payday_cycle?: {
      detected_pattern?: Array<string | number | boolean> | null;
      pattern_description_de?: string | null;
      pattern_description_en?: string | null;
      last_payday?: string;
      next_payday?: string;
      days_until_payday?: number;
      income?: number;
      contracts_paid?: number;
      contracts_upcoming?: number;
      savings?: number;
      other_spending?: number;
      free_to_spend?: number;
      daily_pace_90d?: number;
      projected_discretionary_remaining?: number;
      projected_balance_at_payday?: number;
    };
    benchmarks?: Array<{ name: string; annual_pct: number; period_pct: number; alpha_pct: number }>;
    dividend_interest_calendar?: {
      received_dividends_total: number;
      received_interest_total: number;
      dividend_yield_pct: number;
      expected_annual_interest: number;
      expected_monthly_interest: number;
      dividends_by_month: Record<string, number>;
      interest_by_month: Record<string, number>;
    };
    real_estate?: Array<{
      id: string;
      name: string;
      current_value: number;
      purchase_price: number;
      mortgage: number;
      equity: number;
      pnl: number;
      pnl_pct: number;
    }>;
    goals?: Array<{
      id: string;
      name: string;
      target_amount: number;
      target_date?: string;
      current_amount: number;
      progress_pct: number;
      remaining: number;
    }>;
    breakdown?: Array<{
      name: string;
      direct_value: number;
      indirect_value: number;
      total_value: number;
      weight_pct: number;
      sources: Array<{ via: string; kind: string; value: number; weight_pct: number }>;
    }>;
    position_tags?: Record<string, string>;
  };
  inflation_source?: string;
  macro?: {
    fetched_at?: string;
    refresh_days?: number;
    values?: Record<string, number>;
    periods?: Record<string, string>;
    sources?: Record<string, string>;
  };
  snapshots: SnapshotPoint[];
  accounts: Array<{ name: string; bank: string; type: string; balance: number; currency: string; online: boolean }>;
  manual_accounts?: ManualAccountItem[];
  category_rules?: Array<{ pattern: string; category: string }>;
  budgets?: Record<string, number>;
  connections?: Array<{
    entry_id: string;
    title: string;
    display_title?: string;
    provider_kind?: string;
    type: string;
    online: boolean;
    needs_reauth?: boolean;
    is_paper?: boolean;
  }>;
  traderepublic?: TRStatus | null;
  degraded_providers?: Array<{ name: string; reason: string; cached_at?: string }>;
  reviewed_tx_ids?: string[];
  contracts_lifecycle?: Array<Record<string, any>>;
  contract_merge_candidates?: Array<Record<string, any>>;
  insurances_summary?: Record<string, any>;
  unclear_queue?: {
    uncertain_transfers?: Array<Record<string, any>>;
    uncategorized_merchants?: Array<Record<string, any>>;
    hidden_merchants?: string[];
    total_count?: number;
  };
  hidden_accounts?: string[];
  reimbursements?: Record<string, { category?: string; contract_key?: string | null }>;
  life_areas?: Record<string, any>;
  tax_summary?: Record<string, any>;
  transactions: Array<{
    id?: string;
    date?: string;
    purpose?: string;
    applicant_name?: string;
    applicant?: string;
    display_name?: string;
    payment_method?: string;
    enriched_from?: string;
    source?: string;
    account_id?: string;
    amount?: number;
    currency?: string;
    category?: string;
    is_internal?: boolean;
    logo_url?: string;
  }>;
}
