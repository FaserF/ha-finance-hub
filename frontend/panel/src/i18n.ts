export type Lang = "de" | "en";

export function resolveLang(hassLang?: string | null): Lang {
  const raw = (hassLang || (typeof navigator !== "undefined" ? navigator.language : "de") || "de").toLowerCase();
  return raw.startsWith("de") ? "de" : "en";
}

const STRINGS: Record<string, { de: string; en: string }> = {
  tab_overview: { de: "Übersicht", en: "Overview" },
  tab_portfolio: { de: "Portfolio & X-Ray", en: "Portfolio & X-Ray" },
  tab_cash: { de: "Cash & Zinsen", en: "Cash & Interest" },
  tab_cashflow: { de: "Cashflow & Budgets", en: "Cashflow & Budgets" },
  tab_accounts: { de: "Konten & Import", en: "Accounts & Import" },
  total_net_worth: { de: "Gesamtvermögen", en: "Total Net Worth" },
  depot_value: { de: "Depotwert", en: "Depot Value" },
  cash_liquidity: { de: "Cash & Liquidität", en: "Cash & Liquidity" },
  asset_allocation: { de: "Vermögensaufteilung", en: "Asset Allocation" },
  wealth_by_inst: { de: "Vermögen nach Bank", en: "Wealth by Institution" },
  kennzahlen: { de: "Kennzahlen", en: "Key Metrics" },
  invested_capital: { de: "Investiertes Kapital", en: "Invested Capital" },
  price_gain: { de: "Kursgewinn", en: "Price Gain" },
  realized_gains: { de: "Realisierte Gewinne", en: "Realized Gains" },
  dividends: { de: "Dividenden", en: "Dividends" },
  interest: { de: "Zinsen", en: "Interest" },
  taxes_fees: { de: "Steuern & Gebühren", en: "Taxes & Fees" },
  total_return: { de: "Gesamtertrag", en: "Total Return" },
  depots_clearing: { de: "Depots & Verrechnungskonten", en: "Depots & Clearing Accounts" },
  accounts_cash: { de: "Konten", en: "Accounts" },
  benchmark_cmp: { de: "Portfolio vs. Benchmark Vergleich", en: "Portfolio vs. Benchmark" },
  div_int_cal: { de: "Dividenden- & Zinskalender", en: "Dividend & Interest Calendar" },
  financial_goals: { de: "Finanzziele", en: "Financial Goals" },
  wealth_sim: { de: "Vermögenssimulation", en: "Wealth Simulation" },
  real_estate: { de: "Immobilien", en: "Real Estate" },
  positions_twror: { de: "Positionen & TWROR", en: "Positions & TWROR" },
  top_flop: { de: "Top & Flop Holdings", en: "Top & Flop Holdings" },
  all_positions: { de: "Alle Positionen", en: "All Positions" },
  bookings: { de: "Buchungen", en: "Bookings" },
  informer_title: { de: "Finanzfluss Informer Suche & Details", en: "Finanzfluss Informer Search & Details" },
  income_30d: { de: "Einnahmen (30T)", en: "Income (30d)" },
  expenses_30d: { de: "Ausgaben (30T)", en: "Expenses (30d)" },
  net_cashflow: { de: "Netto-Cashflow", en: "Net Cashflow" },
  savings_rate: { de: "Sparquote", en: "Savings Rate" },
  avail_income: { de: "Verfügbares Einkommen", en: "Available Income" },
  income_exp_chart: { de: "Einnahmen & Ausgaben", en: "Income & Expenses" },
  tx_ledger: { de: "Transaktionen", en: "Transaction Ledger" },
  subs_detected: { de: "Erkannte Abos", en: "Detected Subscriptions" },
  show_internal: { de: "Interne Umbuchungen", en: "Show internal" },
  only_unreviewed: { de: "Nur ungeprüfte", en: "Unreviewed only" },
  mark_all_reviewed: { de: "✔ Alle als geprüft markieren", en: "✔ Mark all reviewed" },
  connected_inst: { de: "Verbundene Banken & Broker", en: "Connected Institutions" },
};

export function tr(lang: Lang, key: string): string {
  const entry = STRINGS[key];
  return entry ? entry[lang] : key;
}
