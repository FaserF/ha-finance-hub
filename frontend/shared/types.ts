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

export interface CopilotSnapshot {
  portfolio: {
    total_net_worth: number;
    total_cash: number;
    total_depot: number;
    etfs_total: number;
    stocks_total: number;
    crypto_total: number;
    all_positions?: Array<{ name?: string; isin?: string; value?: number; asset_class?: string; gain_pct?: number }>;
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
  transactions: Array<{ date?: string; purpose?: string; applicant?: string; amount?: number; category?: string }>;
}
