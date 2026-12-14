import { describe, expect, it, vi } from "vitest";
import "./index";
import type { FinTSCopilotPanel } from "./index";

describe("finance-hub-panel", () => {
  it("renders HA topbar with sidebar/back buttons, adaptive nav, and KPI hero", async () => {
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
            isin: "IE00B4L5Y983",
            broker: "Trade Republic",
            asset_class: "etf",
            quantity: 100,
            market_value: 10000,
            profit_loss: 1200,
            profit_loss_percent: 13.6,
          },
        ],
        cash_accounts: [{ name: "Giro", broker: "ING", balance: 25000, interest_rate: 1.5 }],
      },
      snapshots: [
        { date: "2026-12-01", net_worth: 120000, depot: 95000, cash: 25000 },
        { date: "2026-12-14", net_worth: 125000, depot: 100000, cash: 25000 },
      ],
      accounts: [{ bank: "ING", name: "Giro", balance: 25000 }],
      transactions: [],
      connections: [{ title: "ING", type: "fints" }],
    });
    el.hass = { callWS, callService: vi.fn() };
    document.body.appendChild(el);
    await new Promise((r) => setTimeout(r, 30));
    await el.updateComplete;

    const root = el.shadowRoot!;
    expect(root.querySelector(".ha-topbar-title")?.textContent).toContain("Finance & Banking Hub");
    expect(root.querySelector('button[aria-label="Toggle Home Assistant sidebar"]')).toBeTruthy();
    expect(root.querySelector('button[aria-label="Back to Home Assistant"]')).toBeTruthy();
    expect(root.querySelector(".hero")?.textContent).toContain("125");

    let menuFired = false;
    el.addEventListener("hass-toggle-menu", () => {
      menuFired = true;
    });
    (root.querySelector('button[aria-label="Toggle Home Assistant sidebar"]') as HTMLButtonElement).click();
    expect(menuFired).toBe(true);

    (root.querySelector('button[aria-label="Filter banks and asset classes"]') as HTMLButtonElement).click();
    await el.updateComplete;
    expect(root.querySelector(".filter-bar")).toBeTruthy();

    el.remove();
  });
});
