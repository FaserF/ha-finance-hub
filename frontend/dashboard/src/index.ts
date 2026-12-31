import { css, html, nothing } from "lit";
import {
  HaDashboardCardBase,
  fmtCurrency,
  fmtPercent,
  haUiTokens,
  registerFaserfCustomCard,
  registerFaserfCustomStrategy,
  resolveLocale,
  type DashboardHassLike,
  type LovelaceGridOptions,
} from "@faserf/ha-ui";

function isDe(hass?: DashboardHassLike): boolean {
  return resolveLocale(hass).toLowerCase().startsWith("de");
}

function fmtMoney(n: number | null, hass?: DashboardHassLike, compact = false): string {
  if (n === null) return "—";
  const locale = resolveLocale(hass);
  return compact
    ? fmtCurrency(n, "EUR", { locale, notation: "compact", maximumFractionDigits: 1 })
    : fmtCurrency(n, "EUR", { locale, maximumFractionDigits: 0 });
}

const cardStyles = [
  haUiTokens,
  css`
    :host { display: block; }
    ha-card {
      display: block;
      box-sizing: border-box;
      padding: 16px;
      border-radius: 18px;
      background: var(--faserf-surface, var(--card-background-color));
      border: 1px solid var(--faserf-border, var(--divider-color));
      color: var(--faserf-text, var(--primary-text-color));
      font-family: var(--faserf-font-sans, system-ui, sans-serif);
    }
    .hdr { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }
    .title { font-size: 0.78rem; font-weight: 700; letter-spacing: 0.05em; text-transform: uppercase; color: var(--faserf-text-muted, var(--secondary-text-color)); }
    .hero { font-size: clamp(1.5rem, 4vw, 2.05rem); font-weight: 800; font-variant-numeric: tabular-nums; margin: 2px 0 8px; }
    .row { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 0.86rem; padding: 4px 0; }
    .bar { height: 7px; border-radius: 999px; background: var(--faserf-surface-2, rgba(255, 255, 255, 0.08)); overflow: hidden; margin-top: 3px; }
    .fill { height: 100%; border-radius: 999px; }
    .muted { color: var(--faserf-text-muted, var(--secondary-text-color)); font-size: 0.82rem; }
    .link-pill {
      display: inline-flex; align-items: center; padding: 4px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 600;
      background: color-mix(in srgb, var(--faserf-accent, var(--primary-color)) 16%, transparent);
      color: var(--faserf-accent, var(--primary-color)); text-decoration: none;
    }
    .link-pill:focus-visible, a:focus-visible { outline: 2px solid var(--faserf-accent, var(--primary-color)); outline-offset: 2px; border-radius: 8px; }
  `,
];

abstract class FinanceHubCardBase extends HaDashboardCardBase {
  static styles = cardStyles;

  protected findNum(suffixes: string | string[]): number | null {
    const list = Array.isArray(suffixes) ? suffixes : [suffixes];
    const states = this.hass?.states ?? {};
    for (const suffix of list) {
      for (const [eid, obj] of Object.entries(states)) {
        if (eid.startsWith("sensor.") && eid.endsWith(suffix)) {
          const raw = obj?.state;
          if (raw === "unavailable" || raw === "unknown" || raw === undefined || raw === "") continue;
          const n = Number(raw);
          if (Number.isFinite(n)) return n;
        }
      }
    }
    return null;
  }

  static getStubConfig(): Record<string, unknown> {
    return {};
  }

  getCardSize(): number { return 3; }

  getGridOptions(): LovelaceGridOptions {
    return { columns: 6, rows: 3, min_columns: 4, min_rows: 2 };
  }
}

export class FinanceHubNetWorthCard extends FinanceHubCardBase {
  render() {
    if (!this.hass) return html`<ha-card><div class="muted">—</div></ha-card>`;
    const de = isDe(this.hass);
    const nw = this.findNum(["_aggregated_net_worth", "_total_net_worth"]);
    const depot = this.findNum(["_aggregated_depot_value", "_total_depot"]);
    const cash = this.findNum(["_total_cash_savings", "_total_cash"]);
    return html`
      <ha-card>
        <div class="hdr">
          <span class="title">${de ? "Nettovermögen" : "Net Worth"}</span>
          <a class="link-pill" href="/finance-hub">${de ? "Öffnen →" : "Open →"}</a>
        </div>
        <div class="hero">${nw === null ? (de ? "Nicht verfügbar" : "Unavailable") : fmtMoney(nw, this.hass)}</div>
        <div class="row"><span>${de ? "Depot" : "Portfolio"}</span><strong>${fmtMoney(depot, this.hass, true)}</strong></div>
        <div class="row"><span>${de ? "Cash & Giro" : "Cash"}</span><strong>${fmtMoney(cash, this.hass, true)}</strong></div>
      </ha-card>
    `;
  }
}

export class FinanceHubAllocationCard extends FinanceHubCardBase {
  render() {
    if (!this.hass) return html`<ha-card><div class="muted">—</div></ha-card>`;
    const de = isDe(this.hass);
    const parts = [
      { label: "ETFs", val: this.findNum(["_etfs_total_value", "_etfs_total"]) ?? 0, color: "var(--faserf-accent, var(--primary-color))" },
      { label: de ? "Aktien" : "Stocks", val: this.findNum(["_stocks_total_value", "_stocks_total"]) ?? 0, color: "var(--faserf-ok, var(--success-color))" },
      { label: de ? "ETCs / Gold" : "ETCs / Gold", val: this.findNum(["_etcs_commodities_total_value", "_etc_total"]) ?? 0, color: "var(--faserf-warn, var(--warning-color))" },
      { label: de ? "Krypto" : "Crypto", val: this.findNum(["_crypto_total_value", "_crypto_total"]) ?? 0, color: "var(--faserf-purple, #8b5cf6)" },
      { label: "Cash", val: this.findNum(["_total_cash_savings", "_total_cash"]) ?? 0, color: "var(--faserf-info, var(--info-color))" },
    ];
    const total = parts.reduce((s, p) => s + p.val, 0);
    return html`
      <ha-card>
        <div class="hdr">
          <span class="title">${de ? "Asset-Allokation" : "Asset Allocation"}</span>
          <a class="link-pill" href="/finance-hub?tab=portfolio">X-Ray →</a>
        </div>
        ${total <= 0
          ? html`<div class="muted">${de ? "Noch keine Positionsdaten verfügbar." : "No position data available yet."}</div>`
          : parts.map((p) => {
              const pct = (p.val / total) * 100;
              return html`
                <div style="margin-bottom:8px;">
                  <div class="row"><span>${p.label}</span><span>${fmtMoney(p.val, this.hass, true)} · ${pct.toFixed(1)}%</span></div>
                  <div class="bar"><div class="fill" style="width:${pct.toFixed(1)}%;background:${p.color};"></div></div>
                </div>
              `;
            })}
      </ha-card>
    `;
  }
}

export class FinanceHubCashflowCard extends FinanceHubCardBase {
  render() {
    if (!this.hass) return html`<ha-card><div class="muted">—</div></ha-card>`;
    const de = isDe(this.hass);
    const inc = this.findNum(["_income_30d", "_monthly_income"]);
    const exp = this.findNum(["_expenses_30d", "_monthly_expenses"]);
    const sr = this.findNum(["_savings_rate_30d", "_monthly_savings_rate"]);
    return html`
      <ha-card>
        <div class="hdr">
          <span class="title">${de ? "Cashflow (30 Tage)" : "Cashflow (30d)"}</span>
          <a class="link-pill" href="/finance-hub?tab=cashflow">${de ? "Budgets →" : "Budgets →"}</a>
        </div>
        ${inc === null && exp === null
          ? html`<div class="muted">${de ? "Noch keine Cashflow-Daten." : "No cashflow data yet."}</div>`
          : html`
              <div class="row"><span>${de ? "Einnahmen" : "Income"}</span><strong>${fmtMoney(inc, this.hass)}</strong></div>
              <div class="row"><span>${de ? "Ausgaben" : "Expenses"}</span><strong>${fmtMoney(exp, this.hass)}</strong></div>
              <div class="row"><span>${de ? "Sparquote" : "Savings Rate"}</span><strong>${sr === null ? "—" : fmtPercent(sr / 100, { locale: resolveLocale(this.hass) })}</strong></div>
            `}
      </ha-card>
    `;
  }
}

export class FinanceHubSyncBadge extends FinanceHubCardBase {
  getCardSize(): number { return 1; }
  getGridOptions(): LovelaceGridOptions { return { columns: 4, rows: 1, min_columns: 3, min_rows: 1 }; }

  render() {
    const de = isDe(this.hass);
    return html`
      <ha-card style="padding:10px 14px;display:flex;align-items:center;justify-content:space-between;gap:8px;">
        <span style="font-weight:700;font-size:0.9rem;">Finance Hub</span>
        <a class="link-pill" href="/finance-hub">${de ? "Öffnen →" : "Open →"}</a>
      </ha-card>
    `;
  }
}

export class FinanceHubPortfolioDashboardStrategy extends HTMLElement {
  static async generate(_info?: unknown): Promise<{ title: string; views: unknown[] }> {
    return {
      title: "Finance Hub",
      views: [
        {
          title: "Overview",
          path: "overview",
          cards: [
            { type: "custom:finance-hub-net-worth-card" },
            { type: "custom:finance-hub-allocation-card" },
            { type: "custom:finance-hub-cashflow-card" },
            { type: "custom:finance-hub-sync-badge" },
          ],
        },
      ],
    };
  }
}

const defineSafe = (tag: string, cls: CustomElementConstructor) => {
  if (!customElements.get(tag)) customElements.define(tag, cls);
};

defineSafe("finance-hub-net-worth-card", FinanceHubNetWorthCard);
defineSafe("finance-hub-allocation-card", FinanceHubAllocationCard);
defineSafe("finance-hub-cashflow-card", FinanceHubCashflowCard);
defineSafe("finance-hub-sync-badge", FinanceHubSyncBadge);
defineSafe(
  "ll-strategy-dashboard-finance-hub-portfolio-dashboard",
  class extends (FinanceHubPortfolioDashboardStrategy as unknown as CustomElementConstructor) {},
);
defineSafe(
  "ll-strategy-dashboard-finance-hub",
  class extends (FinanceHubPortfolioDashboardStrategy as unknown as CustomElementConstructor) {},
);

registerFaserfCustomCard({
  type: "finance-hub-net-worth-card",
  name: "Finance Hub: Net Worth",
  description: "Displays consolidated net worth, depot, and cash balances.",
});
registerFaserfCustomCard({
  type: "finance-hub-allocation-card",
  name: "Finance Hub: Asset Allocation",
  description: "Displays ETF, stock, crypto, and cash allocation bars.",
});
registerFaserfCustomCard({
  type: "finance-hub-cashflow-card",
  name: "Finance Hub: Cashflow",
  description: "Displays monthly income, expenses, and savings rate.",
});
registerFaserfCustomCard({
  type: "finance-hub-sync-badge",
  name: "Finance Hub: Quick Link",
  description: "Compact shortcut badge to the Finance & Banking Hub panel.",
});
registerFaserfCustomStrategy({
  type: "custom:finance-hub",
  strategyType: "dashboard",
  name: "Finance Hub Dashboard Strategy",
});

export const CARD_TAGS = [
  "finance-hub-net-worth-card",
  "finance-hub-allocation-card",
  "finance-hub-cashflow-card",
  "finance-hub-sync-badge",
] as const;

void nothing;
