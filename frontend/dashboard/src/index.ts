import { LitElement, css, html, svg } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { HassLike } from "../../types";

const fmtEur = (n: number): string =>
  new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR", maximumFractionDigits: 0 }).format(n || 0);

const sharedCardCss = css`
  :host {
    --fh-accent: var(--faserf-accent, var(--accent, var(--primary-color)));
    --fh-pos: var(--faserf-ok, var(--ok, var(--success-color)));
    --fh-neg: var(--faserf-err, var(--err, var(--error-color)));
    --fh-warn: var(--faserf-warn, var(--warn, var(--warning-color)));
    --fh-cyan: var(--faserf-info, var(--info, var(--accent)));
    --fh-muted: var(--faserf-text-muted, var(--muted, var(--secondary-text-color)));
    --fh-border: var(--faserf-border, var(--border, var(--divider-color)));
  }
  ha-card { padding: 16px; display: block; border-radius: 16px; }
  .hdr { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .title-wrap { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 0.95rem; }
  .link-pill {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 3px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 600;
    background: color-mix(in srgb, var(--fh-accent) 14%, transparent); color: var(--fh-accent); text-decoration: none;
  }
  .k { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--fh-muted); font-weight: 600; }
  .v { font-weight: 700; font-size: 1rem; margin-top: 2px; font-variant-numeric: tabular-nums; }
  .hdr-gap { margin-bottom: 6px; }
  .pos { color: var(--fh-pos); font-variant-numeric: tabular-nums; }
  .neg { color: var(--fh-neg); font-variant-numeric: tabular-nums; }
  .seg-depot { background: var(--fh-accent); }
  .seg-stocks { background: var(--fh-pos); }
  .seg-crypto { background: var(--fh-warn); }
  .seg-cash { background: var(--fh-cyan); }
  .nw-bar { display: flex; height: 6px; border-radius: 999px; overflow: hidden; background: var(--secondary-background-color); margin-bottom: 10px; }
`;

const prismIcon = () => svg`<svg width="18" height="18" viewBox="0 0 32 32" fill="none" aria-hidden="true">
  <defs><linearGradient id="fhCardPrism" x1="4" y1="4" x2="28" y2="28" gradientUnits="userSpaceOnUse">
    <stop offset="0%" stop-color="var(--faserf-accent, var(--primary-color))"/><stop offset="50%" stop-color="var(--faserf-info, var(--accent))"/><stop offset="100%" stop-color="var(--faserf-ok, var(--success-color))"/>
  </linearGradient></defs>
  <polygon points="16,2 29,16 16,30 3,16" fill="url(#fhCardPrism)" fill-opacity="0.25" stroke="url(#fhCardPrism)" stroke-width="2.2"/>
  <polyline points="10,20 14,15 17,18 22,11" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
</svg>`;

@customElement("finance-hub-networth-card")
export class FinTSNetWorthCard extends LitElement {
  @property({ attribute: false }) public hass?: HassLike;
  @state() private _config: Record<string, unknown> = {};

  static styles = [
    sharedCardCss,
    css`
      .hero { font-size: 1.85rem; font-weight: 800; letter-spacing: -0.03em; margin: 10px 0 12px; }
      .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
      .box { background: var(--secondary-background-color); border: 1px solid var(--fh-border); border-radius: 11px; padding: 9px 11px; }
    `,
  ];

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
    const bank = typeof this._config.bank === "string" ? this._config.bank : "";
    const href = bank ? `/finance-hub?bank=${encodeURIComponent(bank)}` : "/finance-hub";
    const nw = this._num("_net_worth");
    const depot = this._num("_total_depot");
    const cash = this._num("_total_cash");
    const tot = Math.max(depot + cash, 1);
    return html`
      <ha-card>
        <div class="hdr">
          <span class="title-wrap">${prismIcon()} ${(this._config.title as string) || "Net Worth"}</span>
          <a class="link-pill" href=${href}>Open Copilot →</a>
        </div>
        <div class="hero">${fmtEur(nw)}</div>
        <div class="nw-bar">
          <div class="seg-depot" style="width:${((depot / tot) * 100).toFixed(1)}%"></div>
          <div class="seg-cash" style="width:${((cash / tot) * 100).toFixed(1)}%"></div>
        </div>
        <div class="grid">
          <div class="box"><div class="k">Depot (${Math.round((depot / tot) * 100)}%)</div><div class="v">${fmtEur(depot)}</div></div>
          <div class="box"><div class="k">Cash (${Math.round((cash / tot) * 100)}%)</div><div class="v">${fmtEur(cash)}</div></div>
        </div>
      </ha-card>
    `;
  }
}

@customElement("finance-hub-allocation-card")
export class FinTSAllocationCard extends LitElement {
  @property({ attribute: false }) public hass?: HassLike;
  public setConfig(): void {}

  static styles = [
    sharedCardCss,
    css`
      .bar { display: flex; height: 11px; border-radius: 999px; overflow: hidden; background: var(--secondary-background-color); margin: 12px 0; }
      .legend { display: flex; flex-wrap: wrap; gap: 10px; font-size: 0.78rem; color: var(--fh-muted); }
      .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; margin-right: 5px; }
    `,
  ];

  private _num(suffix: string): number {
    const states = this.hass?.states ?? {};
    const k = Object.keys(states).find((id) => id.startsWith("sensor.") && id.endsWith(suffix));
    const n = k ? Number(states[k].state) : 0;
    return Number.isFinite(n) && n > 0 ? n : 0;
  }

  protected render() {
    const etfs = this._num("_etfs_total");
    const stocks = this._num("_stocks_total");
    const crypto = this._num("_crypto_total");
    const cash = this._num("_total_cash");
    const tot = etfs + stocks + cash + crypto || 1;
    return html`
      <ha-card>
        <div class="hdr">
          <span class="title-wrap">${prismIcon()} Asset Allocation</span>
          <a class="link-pill" href="/finance-hub?tab=portfolio">X-Ray →</a>
        </div>
        <div class="bar">
          <div class="seg-depot" style="width:${(etfs / tot) * 100}%"></div>
          <div class="seg-stocks" style="width:${(stocks / tot) * 100}%"></div>
          <div class="seg-crypto" style="width:${(crypto / tot) * 100}%"></div>
          <div class="seg-cash" style="width:${(cash / tot) * 100}%"></div>
        </div>
        <div class="legend">
          <span><span class="dot seg-depot"></span>ETFs ${Math.round((etfs / tot) * 100)}%</span>
          <span><span class="dot seg-stocks"></span>Stocks ${Math.round((stocks / tot) * 100)}%</span>
          <span><span class="dot seg-crypto"></span>Crypto ${Math.round((crypto / tot) * 100)}%</span>
          <span><span class="dot seg-cash"></span>Cash ${Math.round((cash / tot) * 100)}%</span>
        </div>
      </ha-card>
    `;
  }
}

@customElement("finance-hub-cashflow-card")
export class FinTSCashflowCard extends LitElement {
  @property({ attribute: false }) public hass?: HassLike;
  public setConfig(): void {}

  static styles = [
    sharedCardCss,
    css`
      .row { display: flex; justify-content: space-between; align-items: center; padding: 7px 0; border-bottom: 1px solid var(--fh-border); font-size: 0.86rem; }
      .row:last-child { border-bottom: none; padding-bottom: 0; }
    `,
  ];

  private _num(suffix: string): number {
    const states = this.hass?.states ?? {};
    const k = Object.keys(states).find((id) => id.startsWith("sensor.") && id.endsWith(suffix));
    const n = k ? Number(states[k].state) : 0;
    return Number.isFinite(n) ? n : 0;
  }

  protected render() {
    return html`
      <ha-card>
        <div class="hdr hdr-gap">
          <span class="title-wrap">${prismIcon()} Cashflow (30d)</span>
          <a class="link-pill" href="/finance-hub?tab=cashflow">Budgets →</a>
        </div>
        <div class="row"><span>Income</span><b class="pos">${fmtEur(this._num("_monthly_income") || this._num("_income_30d"))}</b></div>
        <div class="row"><span>Expenses</span><b class="neg">${fmtEur(this._num("_monthly_expenses") || this._num("_expenses_30d"))}</b></div>
        <div class="row"><span>Savings Rate</span><b>${(this._num("_savings_rate") || this._num("_savings_rate_30d")).toFixed(1)}%</b></div>
      </ha-card>
    `;
  }
}

@customElement("finance-hub-sync-badge")
export class FinTSSyncBadge extends LitElement {
  static styles = [
    sharedCardCss,
    css`
      a {
        display: inline-flex; align-items: center; gap: 6px;
        padding: 5px 12px; border-radius: 999px;
        background: linear-gradient(135deg, var(--fh-accent), var(--fh-cyan));
        color: var(--text-primary-color, var(--card-background-color)); font-size: 0.8rem; font-weight: 600; text-decoration: none;
      }
    `,
  ];
  protected render() {
    return html`<a href="/finance-hub">${prismIcon()} Finance Copilot</a>`;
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
                { type: "custom:finance-hub-cashflow-card" },
              ],
            },
          ],
        },
      ],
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
    { type: "finance-hub-networth-card", name: "Finance Hub Net Worth Card", description: "Copilot-style net worth hero card (optional bank filter)" },
    { type: "finance-hub-allocation-card", name: "Finance Hub Allocation Card", description: "Unified proportional asset allocation bar" },
    { type: "finance-hub-cashflow-card", name: "Finance Hub Cashflow Card", description: "30d income, expenses & savings rate" },
  );
  if (!Array.isArray(w.customStrategies)) w.customStrategies = [];
  if (!w.customStrategies.some((s) => (s as { type?: string })?.type === "custom:finance-hub-portfolio-dashboard")) {
    w.customStrategies.push({
      type: "custom:finance-hub-portfolio-dashboard",
      name: "Finance Copilot Dashboard",
    });
  }
}
