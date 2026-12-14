import { LitElement, css, html } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { HassLike } from "../../shared/types";

const fmtEur = (n: number): string =>
  new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR", maximumFractionDigits: 0 }).format(n);

@customElement("finance-hub-networth-card")
export class FinTSNetWorthCard extends LitElement {
  @property({ attribute: false }) public hass?: HassLike;
  @state() private _config: Record<string, unknown> = {};

  static styles = css`
    ha-card { padding: 16px; display: block; }
    .hdr { display: flex; justify-content: space-between; align-items: center; }
    .hero { font-size: 1.7rem; font-weight: 700; margin: 8px 0 12px; color: var(--primary-color); }
    .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
    .box { background: var(--secondary-background-color); border-radius: 10px; padding: 8px 10px; }
    .k { font-size: 0.75rem; color: var(--secondary-text-color); }
    .v { font-weight: 600; font-size: 0.95rem; }
    a { color: var(--primary-color); text-decoration: none; font-size: 0.85rem; font-weight: 500; }
  `;

  public setConfig(config: Record<string, unknown>): void {
    this._config = config ?? {};
  }

  private _num(suffix: string): number {
    const states = this.hass?.states ?? {};
    const k = Object.keys(states).find((id) => id.startsWith("sensor.") && id.endsWith(suffix));
    const n = k ? Number(states[k].state) : 0;
    return Number.isFinite(n) ? n : 0;
  }

  protected render() {
    return html`
      <ha-card>
        <div class="hdr">
          <span style="font-weight:600;">${(this._config.title as string) || "Net Worth"}</span>
          <a href="/finance-hub">Open Copilot</a>
        </div>
        <div class="hero">${fmtEur(this._num("_net_worth"))}</div>
        <div class="grid">
          <div class="box"><div class="k">Depot</div><div class="v">${fmtEur(this._num("_total_depot"))}</div></div>
          <div class="box"><div class="k">Cash</div><div class="v">${fmtEur(this._num("_total_cash"))}</div></div>
        </div>
      </ha-card>
    `;
  }
}

@customElement("finance-hub-allocation-card")
export class FinTSAllocationCard extends LitElement {
  @property({ attribute: false }) public hass?: HassLike;
  public setConfig(): void {}
  static styles = css`
    ha-card { padding: 14px 16px; display: block; }
    .bar { display: flex; height: 10px; border-radius: 999px; overflow: hidden; background: var(--secondary-background-color); margin: 10px 0; }
    .legend { display: flex; flex-wrap: wrap; gap: 10px; font-size: 0.78rem; color: var(--secondary-text-color); }
  `;
  private _num(suffix: string): number {
    const states = this.hass?.states ?? {};
    const k = Object.keys(states).find((id) => id.startsWith("sensor.") && id.endsWith(suffix));
    const n = k ? Number(states[k].state) : 0;
    return Number.isFinite(n) && n > 0 ? n : 0;
  }
  protected render() {
    const etfs = this._num("_etfs_total");
    const stocks = this._num("_stocks_total");
    const cash = this._num("_total_cash");
    const crypto = this._num("_crypto_total");
    const tot = etfs + stocks + cash + crypto || 1;
    return html`
      <ha-card>
        <strong style="font-size:0.95rem;">Asset Allocation</strong>
        <div class="bar">
          <div style="width:${(etfs / tot) * 100}%;background:#3b82f6;"></div>
          <div style="width:${(stocks / tot) * 100}%;background:#8b5cf6;"></div>
          <div style="width:${(cash / tot) * 100}%;background:#10b981;"></div>
          <div style="width:${(crypto / tot) * 100}%;background:#f59e0b;"></div>
        </div>
        <div class="legend">
          <span>ETFs ${Math.round((etfs / tot) * 100)}%</span>
          <span>Stocks ${Math.round((stocks / tot) * 100)}%</span>
          <span>Cash ${Math.round((cash / tot) * 100)}%</span>
          <span>Crypto ${Math.round((crypto / tot) * 100)}%</span>
        </div>
      </ha-card>
    `;
  }
}

@customElement("finance-hub-cashflow-card")
export class FinTSCashflowCard extends LitElement {
  @property({ attribute: false }) public hass?: HassLike;
  public setConfig(): void {}
  static styles = css`ha-card { padding: 14px 16px; display: block; } .row { display: flex; justify-content: space-between; margin-top: 8px; }`;
  private _num(suffix: string): number {
    const states = this.hass?.states ?? {};
    const k = Object.keys(states).find((id) => id.startsWith("sensor.") && id.endsWith(suffix));
    const n = k ? Number(states[k].state) : 0;
    return Number.isFinite(n) ? n : 0;
  }
  protected render() {
    return html`
      <ha-card>
        <strong style="font-size:0.95rem;">Monthly Cashflow</strong>
        <div class="row"><span>Income</span><b style="color:#10b981;">${fmtEur(this._num("_monthly_income"))}</b></div>
        <div class="row"><span>Expenses</span><b style="color:#ef4444;">${fmtEur(this._num("_monthly_expenses"))}</b></div>
        <div class="row"><span>Savings Rate</span><b>${this._num("_savings_rate").toFixed(1)}%</b></div>
      </ha-card>
    `;
  }
}

@customElement("finance-hub-sync-badge")
export class FinTSSyncBadge extends LitElement {
  static styles = css`a { display: inline-flex; padding: 4px 10px; border-radius: 999px; background: var(--primary-color); color: var(--text-primary-color, #fff); font-size: 0.8rem; font-weight: 600; text-decoration: none; }`;
  protected render() {
    return html`<a href="/finance-hub">Finance Copilot</a>`;
  }
}

class FinTSPortfolioDashboardStrategy extends HTMLElement {
  static async generate() {
    return {
      title: "Finance Copilot",
      views: [
        {
          title: "Wealth Overview",
          path: "overview",
          type: "sections",
          sections: [
            {
              type: "grid",
              cards: [
                { type: "custom:finance-hub-networth-card", title: "Net Worth" },
                { type: "custom:finance-hub-allocation-card" },
                { type: "custom:finance-hub-cashflow-card" }
              ]
            }
          ]
        }
      ]
    };
  }
}

if (typeof window !== "undefined") {
  if (!customElements.get("ll-strategy-dashboard-finance-hub-portfolio-dashboard")) {
    customElements.define("ll-strategy-dashboard-finance-hub-portfolio-dashboard", FinTSPortfolioDashboardStrategy);
  }
  const w = window as unknown as { customCards?: unknown[]; customStrategies?: unknown[] };
  w.customCards ??= [];
  w.customCards.push(
    { type: "finance-hub-networth-card", name: "Finance Hub Net Worth Card", description: "Copilot-style net worth hero card" },
    { type: "finance-hub-allocation-card", name: "Finance Hub Allocation Card", description: "Proportional asset allocation bar" },
    { type: "finance-hub-cashflow-card", name: "Finance Hub Cashflow Card", description: "Monthly income, expenses & savings rate" }
  );
  if (!Array.isArray(w.customStrategies)) w.customStrategies = [];
  w.customStrategies.push({
    type: "finance-hub-portfolio-dashboard",
    strategyType: "dashboard",
    name: "Finance Hub Portfolio Dashboard"
  });
}
