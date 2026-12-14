export interface HassLike {
  callWS<T = unknown>(msg: Record<string, unknown>): Promise<T>;
  states?: Record<string, { state: string; attributes: Record<string, unknown> }>;
}

export interface SnapshotPoint {
  date: string;
  net_worth: number;
  total_cash?: number;
  total_depot?: number;
}

export interface TRStatus {
  entry_id: string;
  phone_number: string;
  has_session: boolean;
  has_refresh: boolean;
  session_ttl: number | null;
  refresh_ttl: number | null;
  keep_alive_ok: boolean;
  exemption_total: number;
  exemption_used: number;
  savings_plans_count: number;
}

export interface CopilotSnapshot {
  portfolio: {
    total_net_worth: number;
    total_cash: number;
    total_depot: number;
    etfs_total: number;
    stocks_total: number;
    crypto_total: number;
    all_positions?: Array<{ name?: string; isin?: string; value?: number; asset_class?: string; gain_pct?: number }>;
    deduplicated_accounts?: string[];
  };
  analytics: {
    monthly_income?: number;
    monthly_expenses?: number;
    savings_rate_pct?: number;
    categories?: Record<string, number>;
    subscriptions?: Array<{ merchant?: string; amount?: number }>;
  };
  xray: Record<string, unknown>;
  snapshots: SnapshotPoint[];
  accounts: Array<{ name: string; bank: string; type: string; balance: number; currency: string; online: boolean }>;
  connections?: Array<{ entry_id: string; title: string; type: string; online: boolean }>;
  traderepublic?: TRStatus | null;
  transactions: Array<{ date?: string; purpose?: string; applicant?: string; amount?: number; category?: string }>;
}
