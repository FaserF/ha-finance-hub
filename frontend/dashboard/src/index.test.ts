import { describe, expect, it } from "vitest";
import "./index";

describe("fints dashboard bundle", () => {
  it("registers copilot cards and dashboard strategy", () => {
    expect(customElements.get("fints-networth-card")).toBeDefined();
    expect(customElements.get("fints-allocation-card")).toBeDefined();
    expect(customElements.get("fints-cashflow-card")).toBeDefined();
    expect((window as unknown as { customStrategies: Record<string, unknown> }).customStrategies["custom:fints-portfolio-dashboard"]).toBeDefined();
  });
});
