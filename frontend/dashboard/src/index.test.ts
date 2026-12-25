import { describe, expect, it } from "vitest";
import "./index";

describe("finance-hub dashboard bundle", () => {
  it("registers copilot cards and dashboard strategy", () => {
    expect(customElements.get("finance-hub-net-worth-card")).toBeDefined();
    expect(customElements.get("finance-hub-allocation-card")).toBeDefined();
    expect(customElements.get("finance-hub-cashflow-card")).toBeDefined();
    expect(customElements.get("ll-strategy-dashboard-finance-hub-portfolio-dashboard")).toBeDefined();
  });
});
