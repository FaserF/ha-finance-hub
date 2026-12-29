import { html, render } from "lit";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderAssetLogo, scheduleCategorySuggest } from "../panel-modals";
import { resolveRouteState, syncLocationUrl } from "../panel-routing";
import { renderBankingReviewView } from "./banking-review";
import { renderCashflowAreasView, renderCashflowTaxView } from "./cashflow-areas-tax";
import { renderCashflowContractsView } from "./cashflow-contracts";
import type { PanelViewContext } from "./types";

function makeCtx(snapOverrides: Record<string, any> = {}, uiState: Record<string, any> = {}): PanelViewContext {
  return {
    snap: {
      portfolio: { total_net_worth: 0, total_cash: 0, total_depot: 0, etfs_total: 0, stocks_total: 0, crypto_total: 0 },
      analytics: { subscriptions_monthly_cost: 49.98 },
      xray: { enabled: false },
      snapshots: [],
      accounts: [],
      transactions: [],
      ...snapOverrides,
    },
    lang: "de",
    locale: "de-DE",
    busy: false,
    uiState,
    setUiState: vi.fn((patch: Record<string, unknown>) => Object.assign(uiState, patch)),
    callAction: vi.fn().mockResolvedValue(true),
    renderLogo: (n?: string, u?: string) => renderAssetLogo(n, u),
    renderBankBadge: (n?: string) => html`<span>${n}</span>`,
  } as unknown as PanelViewContext;
}

function mount(tpl: unknown): HTMLDivElement {
  const host = document.createElement("div");
  render(tpl, host);
  return host;
}

afterEach(() => {
  window.history.replaceState(null, "", "/");
  vi.useRealTimers();
});

describe("panel-routing sub & bank params", () => {
  it("syncLocationUrl persists non-default sub and bank and omits defaults", () => {
    syncLocationUrl("banking", "interest", "review", "DKB");
    expect(window.location.search).toBe("?tab=banking&sub=review&bank=DKB");

    syncLocationUrl("banking", "interest", "transactions", "");
    expect(window.location.search).toBe("?tab=banking");

    syncLocationUrl("cashflow", "interest", "contracts", "ING");
    expect(window.location.search).toBe("?tab=cashflow&sub=contracts&bank=ING");

    syncLocationUrl("overview", "interest", "overview", "");
    expect(window.location.search).toBe("");
  });

  it("resolveRouteState parses tab, sub, and bank query params", () => {
    window.history.replaceState(null, "", "/?tab=banking&sub=review&bank=DKB");
    const r = resolveRouteState(false);
    expect(r.tab).toBe("banking");
    expect(r.sub).toBe("review");
    expect(r.globalBank).toBe("DKB");
  });
});

describe("sub-tab views", () => {
  it("renders cadence-grouped contracts, confirm/reject pills, merge banner, logo, and insurances checklist", () => {
    const contracts = [
      {
        merchant_key: "netflix",
        name: "Netflix",
        cadence: "monthly",
        status: "suggested",
        effective_monthly_cost: 17.99,
        effective_annual_cost: 215.88,
        logo_url: "/api/finance_hub/logo/netflix.com",
      },
      {
        merchant_key: "huk",
        name: "HUK Haftpflicht",
        cadence: "yearly",
        status: "confirmed",
        is_insurance: true,
        effective_monthly_cost: 5.0,
        effective_annual_cost: 60.0,
      },
    ];
    const merges = [
      {
        contract_key: "netflix",
        contract_name: "Netflix",
        candidate_key: "netflix-eu",
        candidate_name: "Netflix EU",
        candidate_date: "2026-12-01",
        candidate_amount: 17.99,
        similarity: 0.88,
      },
    ];
    const insurances_summary = {
      count: 1,
      monthly_total: 5.0,
      nearest_cancellation_date: "2027-09-30",
      items: [contracts[1]],
      missing_checklist: [{ label_de: "Hausrat", label_en: "Household" }],
    };

    const ctx = makeCtx({ contracts_lifecycle: contracts, contract_merge_candidates: merges, insurances_summary });
    const el = mount(renderCashflowContractsView(ctx));
    expect(el.textContent).toContain("Netflix");
    expect(el.textContent).toContain("Netflix EU");
    expect(el.querySelector('img[src="/api/finance_hub/logo/netflix.com"]')).toBeTruthy();
    expect(el.textContent).toContain("✓");
    expect(el.textContent).toContain("✕");
    expect(el.textContent).toContain("Monatlich (1)");
    expect(el.textContent).toContain("Jährlich (1)");

    const insCtx = makeCtx({ contracts_lifecycle: contracts, insurances_summary }, { contractsMode: "insurances" });
    const insEl = mount(renderCashflowContractsView(insCtx));
    expect(insEl.textContent).toContain("HUK Haftpflicht");
    expect(insEl.textContent).toContain("Hausrat");
  });

  it("renders banking review pairs, uncategorized merchants, hidden restore, and empty state", () => {
    const emptyEl = mount(renderBankingReviewView(makeCtx({ unclear_queue: {} })));
    expect(emptyEl.querySelector(".empty")).toBeTruthy();

    const ctx = makeCtx({
      unclear_queue: {
        uncertain_transfers: [
          { out_id: "t1", in_id: "t2", out_name: "ING", in_name: "PayPal", out_date: "2026-12-01", in_date: "2026-12-02", score: 72, amount: 150 },
        ],
        uncategorized_merchants: [
          { merchant_key: "mystery-shop", name: "Mystery Shop", count: 3, latest_date: "2026-12-10", total_amount: -45.5 },
        ],
        hidden_merchants: ["old-merchant"],
      },
    });
    const el = mount(renderBankingReviewView(ctx));
    expect(el.textContent).toContain("ING → PayPal");
    expect(el.textContent).toContain("Score 72");
    expect(el.textContent).toContain("Mystery Shop");
    expect(el.querySelector("select")).toBeTruthy();
    expect(el.querySelector("details.ha-disclosure")?.textContent).toContain("old-merchant");
  });

  it("renders life areas presets/KPIs and tax year groups with exclude buttons", () => {
    const areasCtx = makeCtx({
      life_areas: {
        presets: [{ name: "Auto", emoji: "🚗", categories: ["Transport"], contract_keys: [] }],
        areas: [
          {
            id: "a1",
            name: "Wohnung",
            emoji: "🏠",
            monthly_avg: 950,
            fixed_monthly: 800,
            breakdown: [{ name: "Miete", count: 6, monthly_avg: 800 }],
          },
        ],
      },
    });
    const areasEl = mount(renderCashflowAreasView(areasCtx));
    expect(areasEl.textContent).toContain("Auto +");
    expect(areasEl.textContent).toContain("Wohnung");
    expect(areasEl.textContent).toContain("950");
    expect(areasEl.textContent).toContain("Miete");

    const taxCtx = makeCtx(
      {
        tax_summary: {
          years: ["2026", "2025"],
          by_year: {
            "2026": {
              donations: { total: 100, items: [{ name: "DRK", count: 1, total: 100, tx_ids: ["tx1"] }] },
              memberships: { total: 0, items: [] },
              insurances: { total: 60, items: [] },
              tax_payments: { total: 0, items: [] },
            },
          },
        },
      },
      { taxYear: "2026" },
    );
    const taxEl = mount(renderCashflowTaxView(taxCtx));
    expect(taxEl.textContent).toContain("2026");
    expect(taxEl.textContent).toContain("2025");
    expect(taxEl.textContent).toContain("DRK");
    expect(taxEl.querySelectorAll(".card").length).toBe(4);
    expect(taxEl.querySelector("button[title]")).toBeTruthy();
  });
});

describe("scheduleCategorySuggest", () => {
  it("debounces callWS and updates _txCat, skipping edit mode", async () => {
    vi.useFakeTimers();
    const callWS = vi.fn().mockResolvedValue({ category: "Groceries" });
    const host: any = { hass: { callWS }, _txType: "expense", _txCat: "Other", _txEditId: "" };

    scheduleCategorySuggest(host, "Re");
    vi.advanceTimersByTime(300);
    expect(callWS).not.toHaveBeenCalled();

    scheduleCategorySuggest(host, "Rewe Einkauf");
    expect(callWS).not.toHaveBeenCalled();
    vi.advanceTimersByTime(250);
    await Promise.resolve();
    expect(callWS).toHaveBeenCalledWith({
      type: "finance_hub/suggest_category",
      text: "Rewe Einkauf",
      tx_type: "expense",
    });
    expect(host._txCat).toBe("Groceries");

    callWS.mockClear();
    host._txEditId = "existing-1";
    scheduleCategorySuggest(host, "Apotheke");
    vi.advanceTimersByTime(300);
    expect(callWS).not.toHaveBeenCalled();
  });
});
