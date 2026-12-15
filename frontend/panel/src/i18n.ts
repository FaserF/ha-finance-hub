export type Lang = "de" | "en";

export function resolveLang(hassLang?: string | null, override?: "auto" | Lang | null): Lang {
  if (override === "de" || override === "en") return override;
  const nav = typeof navigator !== "undefined" ? navigator.language : "";
  const raw = (hassLang || nav || "de").toLowerCase();
  if (raw.startsWith("de")) return "de";
  if (!hassLang && nav.toLowerCase().startsWith("de")) return "de";
  return raw.startsWith("en") ? "en" : "de";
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
  informer_title: { de: "Wertpapier- & Depot-Suche", en: "Security & Depot Search" },
  income_30d: { de: "Einnahmen (30T)", en: "Income (30d)" },
  expenses_30d: { de: "Ausgaben (30T)", en: "Expenses (30d)" },
  net_cashflow: { de: "Netto-Cashflow", en: "Net Cashflow" },
  savings_rate: { de: "Sparquote", en: "Savings Rate" },
  avail_income: { de: "Verfügbares Einkommen", en: "Available Income" },
  income_exp_chart: { de: "Einnahmen & Ausgaben", en: "Income & Expenses" },
  tx_ledger: { de: "Money Manager", en: "Money Manager" },
  subs_detected: { de: "Erkannte Abos", en: "Detected Subscriptions" },
  show_internal: { de: "Interne Umbuchungen", en: "Show internal" },
  only_unreviewed: { de: "Nur ungeprüfte", en: "Unreviewed only" },
  mark_all_reviewed: { de: "✔ Alle als geprüft markieren", en: "✔ Mark all reviewed" },
  connected_inst: { de: "Verbundene Banken & Broker", en: "Connected Institutions" },
  real_adj: { de: "Real (inflationsber.)", en: "Real (inflation-adj.)" },
  real_adj_tip: { de: "Kaufkraftbereinigtes Nettovermögen abzüglich der aktuellen jährlichen Inflationsrate.", en: "Purchasing-power adjusted net worth after deducting the current annual inflation rate." },
  pnl_tip: { de: "Unrealisierter Buchgewinn/-verlust aller Depotpositionen im Vergleich zum investierten Einstandswert.", en: "Unrealized profit/loss of all depot holdings compared to invested cost basis." },
  est_interest: { de: "Gesch. Zinsen", en: "Est. Interest" },
  est_interest_tip: { de: "Hochgerechneter jährlicher Zinsertrag auf Basis deiner aktuellen Guthaben und Zinssätze (inkl. EZB-Einlagenzins).", en: "Projected annual interest based on current cash balances and configured/ECB interest rates." },
  since: { de: "seit", en: "since" },
  smart_insights: { de: "Smarte Finanz-Analysen", en: "Smart Financial Insights" },
  runway_label: { de: "Notgroschen-Reichweite", en: "Emergency Runway" },
  runway_tip: { de: "Wie viele Monate deine liquiden Konten (Giro + Tagesgeld + Verrechnung) deine durchschnittlichen Monatsausgaben decken.", en: "Months your liquid cash covers average monthly expenses (3–6+ months recommended)." },
  hhi_label: { de: "Diversifikation (HHI)", en: "Diversification (HHI)" },
  hhi_tip: { de: "Effektive Positionszahl nach Herfindahl-Hirschman-Index sowie Gewicht der größten Einzelposition (Top-1) und Top-3.", en: "Effective holdings count via Herfindahl-Hirschman Index plus Top-1 and Top-3 position weights." },
  fire_label: { de: "4%-Regel / FIRE", en: "4% SWR / FIRE" },
  fire_tip: { de: "Monatlich entnehmbare Rente bei 4% p.a. (Trinity-Studie) und geschätzte Jahre bis zur finanziellen Unabhängigkeit (25× Jahresausgaben).", en: "Estimated monthly safe withdrawal at 4% p.a. and years to Financial Independence (25x annual expenses)." },
  pace_label: { de: "Monats-Hochrechnung", en: "MTD Spend Pace" },
  pace_tip: { de: "Lineare Hochrechnung deiner bisherigen Monatsausgaben bis Monatsende im Vergleich zu deinem Monatsdurchschnitt.", en: "Linear projection of month-to-date spending to month-end compared to your monthly average." },
  exemption_label: { de: "Freistellungsauftrag", en: "Exemption Order" },
  exemption_tip: { de: "Verbleibender Sparerpauschbetrag und geschätzte Steuerersparnis (26,375% Abgeltungsteuer inkl. SolZ).", en: "Remaining German tax allowance (Sparerpauschbetrag) and estimated tax saved (26.375%)." },
  lang_auto_tip: { de: "Sprache wechseln (Auto / DE / EN)", en: "Switch language (Auto / DE / EN)" },
};

export function tr(lang: Lang, key: string): string {
  const entry = STRINGS[key];
  return entry ? entry[lang] : key;
}
