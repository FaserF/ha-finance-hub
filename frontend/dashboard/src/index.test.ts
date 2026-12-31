import { describe, expect, it } from "vitest";
import "./index";

describe("finance-hub dashboard bundle", () => {
  it("registers copilot cards and dashboard strategy", () => {
    expect(customElements.get("finance-hub-net-worth-card")).toBeDefined();
    expect(customElements.get("finance-hub-allocation-card")).toBeDefined();
    expect(customElements.get("finance-hub-cashflow-card")).toBeDefined();
    expect(customElements.get("ll-strategy-dashboard-finance-hub-portfolio-dashboard")).toBeDefined();
  });

  it("renders values from real analytics_sensor_descriptions entity IDs", async () => {
    const hass = {
      locale: { language: "en" },
      states: {
        "sensor.finance_hub_aggregated_net_worth": { state: "125000" },
        "sensor.finance_hub_aggregated_depot_value": { state: "100000" },
        "sensor.finance_hub_total_cash_savings": { state: "25000" },
        "sensor.finance_hub_etfs_total_value": { state: "70000" },
        "sensor.finance_hub_stocks_total_value": { state: "20000" },
        "sensor.finance_hub_etcs_commodities_total_value": { state: "5000" },
        "sensor.finance_hub_crypto_total_value": { state: "5000" },
        "sensor.finance_hub_income_30d": { state: "4500" },
        "sensor.finance_hub_expenses_30d": { state: "2700" },
        "sensor.finance_hub_savings_rate_30d": { state: "40" },
      },
    };
    const nw = document.createElement("finance-hub-net-worth-card") as HTMLElement & { hass: unknown; updateComplete: Promise<boolean> };
    nw.hass = hass;
    document.body.appendChild(nw);
    await nw.updateComplete;
    expect(nw.shadowRoot?.textContent).toContain("125,000");

    const alloc = document.createElement("finance-hub-allocation-card") as HTMLElement & { hass: unknown; updateComplete: Promise<boolean> };
    alloc.hass = hass;
    document.body.appendChild(alloc);
    await alloc.updateComplete;
    expect(alloc.shadowRoot?.textContent).toContain("ETFs");
    expect(alloc.shadowRoot?.textContent).toContain("56.0%");

    const cf = document.createElement("finance-hub-cashflow-card") as HTMLElement & { hass: unknown; updateComplete: Promise<boolean> };
    cf.hass = hass;
    document.body.appendChild(cf);
    await cf.updateComplete;
    expect(cf.shadowRoot?.textContent).toContain("4,500");
    expect(cf.shadowRoot?.textContent).toContain("40");

    nw.remove();
    alloc.remove();
    cf.remove();
  });
});
