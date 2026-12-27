import { describe, expect, it, vi } from "vitest";
import { monotonePath } from "./charts";
import "./index";
import type { FinTSCopilotPanel } from "./index";

describe("finance-hub-panel", () => {
  it("renders overflow-proof 3-icon header, 5-tab dock without FAB/gear, strict DE localization, and fixed savings rate", async () => {
    const el = document.createElement("finance-hub-panel") as FinTSCopilotPanel;
    const callWS = vi.fn().mockResolvedValue({
      portfolio: {
        total_net_worth: 125000,
        total_depot: 100000,
        total_cash: 25000,
        etfs_total: 80000,
        stocks_total: 20000,
        crypto_total: 0,
        unrealized_pnl: 12000,
        unrealized_pnl_percent: 13.6,
        by_broker: { "Trade Republic": 75000, ING: 50000 },
        all_positions: [
          {
            name: "MSCI World",
            display_name: "iShares Core MSCI World UCITS ETF",
            isin: "IE00B4L5Y983",
            broker: "Trade Republic",
            asset_class: "etf",
            quantity: 100,
            market_value: 10000,
            profit_loss: 1200,
            profit_loss_percent: 13.6,
          },
        ],
        cash_accounts: [
          { name: "ING Girokonto", broker: "ING", account_category: "girokonto", balance: 25000, interest_rate: 1.5 },
          { name: "ING Extra-Konto", broker: "ING", account_category: "tagesgeld", balance: 0, interest_rate: 1.0 },
        ],
        depots_list: [],
      },
      portfolio_history: [
        { date: "2026-11-01", total_depot: 92000, twror_pct: 0, source: "yahoo_reconstructed" },
        { date: "2026-12-21", total_depot: 100000, twror_pct: 8.7, source: "yahoo_reconstructed" },
      ],
      analytics: {
        income_30d: 4000,
        expenses_30d: 1800,
        net_cashflow_30d: 2200,
        monthly_savings_rate: 55.0,
        savings_rate_30d: 55.0,
        monthly_fixed_total: 850,
        upcoming_fixed_this_month: 200,
        category_stats: {
          available_years: ["2026"],
          by_year: { "2026": { expense: { Housing: 12000, Groceries: 4500 }, income: { Salary: 48000 } } },
          ytd: { expense: { Housing: 12000, Groceries: 4500 }, income: { Salary: 48000 } },
          by_month: {},
        },
        subscriptions: [
          { name: "Internet", cadence: "monthly", amount: 40, monthly_cost: 40, typical_day: 25, is_active: true },
        ],
      },
      xray: {
        enabled: true,
        weighted_ter: 0.2,
        regions: [{ label: "Amerika", value: 65000, pct: 65.0, positions: [] }],
        countries: [{ label: "United States", value: 60000, pct: 60.0 }],
        sectors: [{ label: "Technology", value: 25000, pct: 25.0 }],
        currencies: [{ label: "USD", value: 65000, pct: 65.0 }],
        top_holdings: [{ name: "Apple", weight_pct: 5.2, value: 5200 }],
        performance: { twror_pct: 8.7, cagr_pct: 9.1, volatility_1y_pct: 12.3, sharpe_ratio: 0.5, max_drawdown_pct: 6.4 },
      },
      plus: {
        available_income: {
          income_month: 4000,
          expected_income: 4000,
          income_received: 0,
          expenses_month: 1200,
          upcoming_fixed_costs: 200,
          available_to_month_end: 2600,
          days_remaining: 10,
          daily_budget: 260,
        },
      },
      personal_briefing: [
        { id: "runway", tone: "pos", key: "briefing_runway_strong", target_tab: "banking", params: { months: 13.9 } },
      ],
      snapshots: [
        { date: "2026-12-01", net_worth: 120000, total_depot: 95000, total_cash: 25000 },
        { date: "2026-12-21", net_worth: 125000, total_depot: 100000, total_cash: 25000 },
      ],
      accounts: [{ bank: "ING", name: "ING Girokonto", balance: 25000 }],
      transactions: [],
      connections: [{ entry_id: "1", title: "ING", display_title: "ING", provider_kind: "FinTS", type: "fints", online: true }],
    });
    el.hass = { callWS, callService: vi.fn(), locale: { language: "de" }, user: { name: "Fabian" } };
    document.body.appendChild(el);
    await new Promise((r) => setTimeout(r, 40));
    await el.updateComplete;

    const root = el.shadowRoot!;
    expect(root.querySelector(".ha-topbar-title")?.textContent).toContain("Finance Hub");
    expect(root.querySelector('button[aria-label="Toggle Home Assistant sidebar"]')).toBeTruthy();
    expect(root.querySelector('button[aria-label="Back to Home Assistant"]')).toBeNull();
    // 4-tab nav with unified repo-template bottom dock System/More button
    expect(root.querySelectorAll(".ha-nav-strip button").length).toBe(4);
    expect(root.querySelector(".ha-dock-action")).toBeTruthy();
    expect(root.querySelector(".ha-fab")).toBeNull();
    // Greeting, Briefing, Hero, and fixed Savings Rate
    expect(root.querySelector(".ha-greeting-title")?.textContent).toContain("Fabian");
    expect(root.querySelector(".hero")?.textContent).toContain("125");
    expect(root.textContent).toContain("55,0%");
    expect(root.textContent).toContain("Dein Finanz-Briefing");
    // No Denglisch or technical banner leaks on overview
    expect((root.textContent ?? "").includes("Cached fallback active")).toBe(false);

    // Navigate to Cashflow tab and verify full-year category total + forecast Safe-to-Spend
    const navBtns = root.querySelectorAll(".ha-nav-strip button") as NodeListOf<HTMLButtonElement>;
    navBtns[3].click();
    await el.updateComplete;
    expect(root.textContent).toContain("16.500");
    expect(root.textContent).toContain("2.600");
    expect(root.textContent).toContain("Verträge & Fixkosten");

    // Navigate to Portfolio tab and verify X-Ray + enriched name
    navBtns[2].click();
    await el.updateComplete;
    expect(root.textContent).toContain("Amerika");
    expect(root.textContent).toContain("iShares Core MSCI World UCITS ETF");

    // Navigate to Accounts tab and verify 0 EUR account is inside collapsed disclosure
    navBtns[1].click();
    await el.updateComplete;
    expect(root.querySelector("details.ha-disclosure")).toBeTruthy();

    el.remove();
  });

  it("monotonePath never overshoots vertical cliffs", () => {
    const pts = [
      { x: 0, y: 20 },
      { x: 100, y: 20 },
      { x: 200, y: 170 },
      { x: 300, y: 170 },
      { x: 400, y: 20 },
    ];
    const d = monotonePath(pts);
    const ys = [...d.matchAll(/[MLC]\s*([^CML]+)/g)].flatMap((m) =>
      m[1]
        .trim()
        .split(/\s+/)
        .map((pair) => Number(pair.split(",")[1])),
    );
    expect(Math.min(...ys)).toBeGreaterThanOrEqual(20);
    expect(Math.max(...ys)).toBeLessThanOrEqual(170);
  });
});
