import { LitElement, html, svg } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { CopilotSnapshot, HassLike, PositionItem, XRayDimensionItem } from "../../shared/types";
import { fmtEur, fmtPct, renderDonutChart, renderHorizontalBars, renderNetWorthChart, sliceSnapshots } from "./charts";
import { panelStyles } from "./styles";

type TabId = "overview" | "portfolio" | "cash" | "cashflow" | "accounts";
type RangeId = "7D" | "30D" | "90D" | "YTD" | "1Y" | "MAX";
type XRayDim = "regions" | "countries" | "sectors" | "currencies" | "top_holdings";
type SortKey = "value" | "pnl" | "pnl_pct" | "name";

@customElement("finance-hub-panel")
export class FinTSCopilotPanel extends LitElement {
  static styles = panelStyles;

  @property({ attribute: false }) public hass?: HassLike;
  @state() private _tab: TabId = "overview";
  @state() private _range: RangeId = "90D";
  @state() private _hoverIdx: number | null = null;
  @state() private _snap?: CopilotSnapshot;
  @state() private _busy = false;
  @state() private _error = "";
  @state() private _msg = "";

  // Portfolio filters & X-Ray
  @state() private _xrayDim: XRayDim = "regions";
  @state() private _posSearch = "";
  @state() private _posBroker = "";
  @state() private _posClass = "";
  @state() private _sortKey: SortKey = "value";
  @state() private _sortAsc = false;

  // Cashflow filters & forms
  @state() private _txSearch = "";
  @state() private _showInternal = false;
  @state() private _budgetCat = "";
  @state() private _budgetLimit = "";
  @state() private _rulePat = "";
  @state() private _ruleCat = "";

  // Manual account & CSV import
  @state() private _maId = "";
  @state() private _maName = "";
  @state() private _maBal = "";
  @state() private _maType = "girokonto";
  @state() private _maIban = "";
  @state() private _maRate = "";
  @state() private _impAcc = "";
  @state() private _impSrc = "ing_csv";
  @state() private _impContent = "";

  // Trade Republic inline re-auth
  @state() private _trPhone = "";
  @state() private _trPin = "";
  @state() private _trCode = "";
  @state() private _trProcessId = "";
  @state() private _trAction = "DEVICE_CONFIRMATION";
  @state() private _trCookie = "";
  @state() private _trRefresh = "";

  protected updated(changed: Map<string, unknown>): void {
    if (changed.has("hass") && this.hass && !this._snap && !this._busy) void this._load();
  }

  private async _load(): Promise<void> {
    if (!this.hass) return;
    this._busy = true;
    this._error = "";
    try {
      this._snap = await this.hass.callWS<CopilotSnapshot>({ type: "finance_hub/copilot_snapshot" });
    } catch (err) {
      this._error = err instanceof Error ? err.message : String(err);
    } finally {
      this._busy = false;
    }
  }

  private async _callAction(payload: Record<string, unknown>, okMsg: string): Promise<boolean> {
    if (!this.hass) return false;
    this._busy = true;
    this._error = "";
    this._msg = "";
    try {
      await this.hass.callWS(payload);
      this._msg = okMsg;
      await this._load();
      return true;
    } catch (err) {
      this._error = err instanceof Error ? err.message : String(err);
      return false;
    } finally {
      this._busy = false;
    }
  }

  private _renderOverview() {
    const p = this._snap?.portfolio;
    const pts = this._snap?.snapshots ?? [];
    const slice = sliceSnapshots(pts, this._range);
    const firstVal = slice.length >= 2 ? Number(slice[0].net_worth || 0) : 0;
    const lastVal = slice.length >= 2 ? Number(slice[slice.length - 1].net_worth || 0) : Number(p?.total_net_worth || 0);
    const delta = slice.length >= 2 ? lastVal - firstVal : 0;
    const deltaPct = firstVal > 0 ? (delta / firstVal) * 100 : 0;
    const risk = this._snap?.xray?.performance_risk;
    const byBroker = Object.entries(p?.by_broker || {}).sort((a, b) => b[1] - a[1]);

    return html`
      <div class="card">
        <div class="card-head">
          <div>
            <div class="k">Total Net Worth</div>
            <div class="hero">${fmtEur(p?.total_net_worth, 2)}</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
              <span class="pill ${delta < 0 ? "neg" : "pos"}">${delta >= 0 ? "+" : ""}${fmtEur(delta, 2)} (${fmtPct(deltaPct)}) · ${this._range}</span>
              ${p?.inflation_adjusted_net_worth
                ? html`<span class="pill">Real (inflation-adj.): ${fmtEur(p.inflation_adjusted_net_worth)}</span>`
                : ""}
            </div>
          </div>
          <div class="pills">
            ${(["7D", "30D", "90D", "YTD", "1Y", "MAX"] as RangeId[]).map(
              (r) => html`<button class="sm ${this._range === r ? "active" : ""}" @click=${() => { this._range = r; this._hoverIdx = null; }}>${r}</button>`,
            )}
          </div>
        </div>
        ${renderNetWorthChart(slice, this._hoverIdx, (i) => (this._hoverIdx = i))}
      </div>

      <div class="grid">
        <div class="kpi">
          <div class="k">Depot Value</div>
          <div class="v">${fmtEur(p?.total_depot, 2)}</div>
          <div class="v-sub ${Number(p?.unrealized_pnl || 0) < 0 ? "neg" : "pos"}">
            PnL: ${fmtEur(p?.unrealized_pnl, 2)} (${fmtPct(p?.unrealized_pnl_percent)})
          </div>
        </div>
        <div class="kpi">
          <div class="k">Cash & Liquidity</div>
          <div class="v">${fmtEur(p?.total_cash, 2)}</div>
          <div class="v-sub">Est. Interest: ${fmtEur(p?.expected_annual_interest, 2)}/yr</div>
        </div>
        <div class="kpi">
          <div class="k">CAGR / TWROR</div>
          <div class="v">${risk?.cagr_pct != null ? fmtPct(risk.cagr_pct) : risk?.twror_pct != null ? fmtPct(risk.twror_pct) : "—"}</div>
          <div class="v-sub">1Y Vol: ${risk?.volatility_1y_pct != null ? `${risk.volatility_1y_pct.toFixed(1)}%` : "—"}</div>
        </div>
        <div class="kpi">
          <div class="k">Sharpe / Max DD</div>
          <div class="v">${risk?.sharpe_ratio != null ? risk.sharpe_ratio.toFixed(2) : "—"}</div>
          <div class="v-sub">Max Drawdown: ${risk?.max_drawdown_pct != null ? `${risk.max_drawdown_pct.toFixed(1)}%` : "—"}</div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h3 class="card-title">Asset Allocation</h3></div>
          ${renderDonutChart(
            [
              { label: "ETFs", value: Number(p?.etfs_total || 0), color: "#6366f1" },
              { label: "Stocks", value: Number(p?.stocks_total || 0), color: "#10b981" },
              { label: "Crypto", value: Number(p?.crypto_total || 0), color: "#f59e0b" },
              { label: "Cash", value: Number(p?.total_cash || 0), color: "#06b6d4" },
            ],
            "Total",
            fmtEur(p?.total_net_worth),
          )}
        </div>
        <div class="card">
          <div class="card-head"><h3 class="card-title">Wealth by Institution</h3></div>
          ${byBroker.length
            ? byBroker.map(
                ([name, val]) => html`<div class="row-item"><span>${name}</span><strong>${fmtEur(val, 2)}</strong></div>`,
              )
            : html`<div class="empty">No institution breakdown available yet.</div>`}
        </div>
      </div>
    `;
  }

  private _renderPortfolio() {
    const p = this._snap?.portfolio;
    const xray = this._snap?.xray;
    const positions = p?.all_positions ?? [];
    const totalDepot = Number(p?.total_depot || 0) || positions.reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0);
    const brokers = [...new Set(positions.map((x) => x.broker).filter(Boolean))] as string[];

    const q = this._posSearch.toLowerCase();
    const filtered = positions
      .filter((x) => {
        if (this._posBroker && x.broker !== this._posBroker) return false;
        if (this._posClass && (x.asset_class || "").toLowerCase() !== this._posClass) return false;
        if (q && !`${x.name || ""} ${x.isin || ""} ${x.ticker || ""}`.toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => {
        const dir = this._sortAsc ? 1 : -1;
        if (this._sortKey === "name") return dir * String(a.name || "").localeCompare(String(b.name || ""));
        if (this._sortKey === "pnl") return dir * (Number(a.profit_loss || 0) - Number(b.profit_loss || 0));
        if (this._sortKey === "pnl_pct") return dir * (Number(a.profit_loss_percent ?? a.gain_pct ?? 0) - Number(b.profit_loss_percent ?? b.gain_pct ?? 0));
        return dir * (Number(a.market_value ?? a.value ?? 0) - Number(b.market_value ?? b.value ?? 0));
      });

    const toggleSort = (k: SortKey) => {
      if (this._sortKey === k) this._sortAsc = !this._sortAsc;
      else { this._sortKey = k; this._sortAsc = false; }
    };

    const dimItems = (): Array<{ label: string; pct: number; value?: number }> => {
      if (this._xrayDim === "top_holdings") {
        return (xray?.top_holdings ?? []).map((h) => ({ label: h.name, pct: Number(h.weight_pct || 0), value: h.value }));
      }
      const raw = (xray?.[this._xrayDim] as XRayDimensionItem[] | undefined) ?? [];
      return raw.map((d) => ({ label: d.label, pct: Number(d.pct || 0), value: d.value }));
    };

    const renderMovers = (items: PositionItem[]) =>
      items.length
        ? items.slice(0, 5).map((m) => {
            const pctVal = Number(m.profit_loss_percent ?? m.gain_pct ?? 0);
            return html`
              <div class="row-item">
                <span><strong>${m.name || m.isin}</strong> ${m.broker ? html`<span class="pill">${m.broker}</span>` : ""}</span>
                <strong class="${pctVal >= 0 ? "pos" : "neg"}">${fmtPct(pctVal)} (${fmtEur(m.profit_loss, 2)})</strong>
              </div>
            `;
          })
        : html`<div class="empty">No position return data yet.</div>`;

    return html`
      <div class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">Portfolio X-Ray (Finanzfluss Copilot Style)</h3>
            <span class="sub">
              ${xray?.weighted_ter != null ? `Weighted TER: ${Number(xray.weighted_ter).toFixed(2)}% p.a.` : "Enable X-Ray sensors in HA Entity Registry for live JustETF breakdown"}
            </span>
          </div>
          <div class="pills">
            ${(
              [
                ["regions", "Regions"],
                ["countries", "Countries"],
                ["sectors", "Sectors"],
                ["currencies", "Currencies"],
                ["top_holdings", "Top 10 Holdings"],
              ] as [XRayDim, string][]
            ).map(([k, lbl]) => html`<button class="sm ${this._xrayDim === k ? "active" : ""}" @click=${() => (this._xrayDim = k)}>${lbl}</button>`)}
          </div>
        </div>
        ${renderHorizontalBars(dimItems())}
      </div>

      <div class="grid-2">
        <div class="card"><div class="card-head"><h3 class="card-title">Top 5 Performers</h3></div>${renderMovers(p?.top_movers ?? [])}</div>
        <div class="card"><div class="card-head"><h3 class="card-title">Flop 5 Performers</h3></div>${renderMovers(p?.flop_movers ?? [])}</div>
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">All Positions (${filtered.length})</h3>
          <div class="filters">
            <input type="search" placeholder="Search name, ISIN, ticker..." .value=${this._posSearch}
              @input=${(e: Event) => (this._posSearch = (e.target as HTMLInputElement).value)} />
            <select .value=${this._posBroker} @change=${(e: Event) => (this._posBroker = (e.target as HTMLSelectElement).value)}>
              <option value="">All Brokers</option>
              ${brokers.map((b) => html`<option value=${b}>${b}</option>`)}
            </select>
            <select .value=${this._posClass} @change=${(e: Event) => (this._posClass = (e.target as HTMLSelectElement).value)}>
              <option value="">All Classes</option>
              <option value="etf">ETFs</option>
              <option value="stock">Stocks</option>
              <option value="crypto">Crypto</option>
              <option value="other">Other</option>
            </select>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th @click=${() => toggleSort("name")}>Security</th>
                <th>Broker</th>
                <th>Class</th>
                <th class="num">Qty</th>
                <th class="num" @click=${() => toggleSort("value")}>Value</th>
                <th class="num">Weight</th>
                <th class="num" @click=${() => toggleSort("pnl")}>PnL €</th>
                <th class="num" @click=${() => toggleSort("pnl_pct")}>PnL %</th>
              </tr>
            </thead>
            <tbody>
              ${filtered.map((pos) => {
                const val = Number(pos.market_value ?? pos.value ?? 0);
                const weight = totalDepot > 0 ? (val / totalDepot) * 100 : 0;
                const pnl = Number(pos.profit_loss || 0);
                const pnlPct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
                return html`
                  <tr>
                    <td><strong>${pos.name || pos.isin || "—"}</strong><div class="sub">${pos.isin || pos.ticker || ""}</div></td>
                    <td><span class="pill">${pos.broker || "—"}</span></td>
                    <td>${String(pos.asset_class || "—").toUpperCase()}</td>
                    <td class="num">${pos.quantity != null ? Number(pos.quantity).toFixed(2) : "—"}</td>
                    <td class="num"><strong>${fmtEur(val, 2)}</strong></td>
                    <td class="num">${weight.toFixed(1)}%</td>
                    <td class="num ${pnl >= 0 ? "pos" : "neg"}">${fmtEur(pnl, 2)}</td>
                    <td class="num ${pnlPct >= 0 ? "pos" : "neg"}">${fmtPct(pnlPct)}</td>
                  </tr>
                `;
              })}
            </tbody>
          </table>
        </div>
      </div>
    `;
  }

  private _renderCashHub() {
    const p = this._snap?.portfolio;
    const cashAccs = p?.cash_accounts ?? [];
    const realYield = Number(p?.real_cash_yield_percent ?? 0);
    return html`
      <div class="grid">
        <div class="kpi"><div class="k">Girokonto</div><div class="v">${fmtEur(p?.girokonto_total, 2)}</div></div>
        <div class="kpi"><div class="k">Tagesgeld</div><div class="v">${fmtEur(p?.tagesgeld_total, 2)}</div></div>
        <div class="kpi"><div class="k">Festgeld</div><div class="v">${fmtEur(p?.festgeld_total, 2)}</div></div>
        <div class="kpi"><div class="k">Verrechnungskonto</div><div class="v">${fmtEur(p?.verrechnungskonto_total, 2)}</div></div>
      </div>

      <div class="grid">
        <div class="kpi">
          <div class="k">Projected Annual Interest</div>
          <div class="v pos">${fmtEur(p?.expected_annual_interest, 2)}</div>
          <div class="v-sub">${fmtEur(p?.expected_monthly_interest, 2)} / month</div>
        </div>
        <div class="kpi">
          <div class="k">Weighted Cash Yield</div>
          <div class="v">${Number(p?.weighted_cash_interest_rate || 0).toFixed(2)}%</div>
          <div class="v-sub">ECB Deposit Rate: ${Number(p?.ecb_deposit_rate || 0).toFixed(2)}%</div>
        </div>
        <div class="kpi">
          <div class="k">Real Yield (After Inflation)</div>
          <div class="v ${realYield >= 0 ? "pos" : "neg"}">${fmtPct(realYield)}</div>
          <div class="v-sub">Inflation: ${Number(p?.inflation_rate || 0).toFixed(2)}% (${this._snap?.inflation_source || "ECB"})</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><h3 class="card-title">Liquid Accounts & Interest Rates</h3></div>
        ${cashAccs.length
          ? cashAccs.map(
              (a) => html`
                <div class="row-item">
                  <span>
                    <strong>${a.name}</strong>
                    ${a.broker ? html`<span class="pill">${a.broker}</span>` : ""}
                    ${a.interest_rate != null ? html`<span class="pill accent">${Number(a.interest_rate).toFixed(2)}% p.a.</span>` : ""}
                  </span>
                  <strong>${fmtEur(a.balance, 2)}</strong>
                </div>
              `,
            )
          : html`<div class="empty">No liquid cash accounts detected yet.</div>`}
      </div>
    `;
  }

  private _renderCashflow() {
    const a = this._snap?.analytics;
    const income = Number(a?.income_30d ?? a?.monthly_income ?? 0);
    const expenses = Number(a?.expenses_30d ?? a?.monthly_expenses ?? 0);
    const net = Number(a?.net_cashflow_30d ?? income - expenses);
    const savingsRate = Number(a?.savings_rate_30d ?? a?.savings_rate_pct ?? 0);
    const byCat = a?.by_category ?? a?.categories ?? {};
    const totalCat = Object.values(byCat).reduce((acc, v) => acc + Math.abs(Number(v || 0)), 0) || 1;
    const catBars = Object.entries(byCat)
      .map(([label, v]) => ({ label, value: Math.abs(Number(v || 0)), pct: (Math.abs(Number(v || 0)) / totalCat) * 100 }))
      .sort((x, y) => (y.value ?? 0) - (x.value ?? 0));

    const buckets = a?.budget_buckets ?? a?.budgets ?? {};
    const subs = a?.subscriptions ?? [];
    const rules = this._snap?.category_rules ?? [];

    const q = this._txSearch.toLowerCase();
    const txs = (this._snap?.transactions ?? []).filter((t) => {
      if (!this._showInternal && t.is_internal) return false;
      const hay = `${t.applicant_name || t.applicant || ""} ${t.purpose || ""} ${t.category || ""}`.toLowerCase();
      return !q || hay.includes(q);
    });

    return html`
      <div class="grid">
        <div class="kpi"><div class="k">Income (30d)</div><div class="v pos">${fmtEur(income, 2)}</div></div>
        <div class="kpi"><div class="k">Expenses (30d)</div><div class="v neg">${fmtEur(expenses, 2)}</div></div>
        <div class="kpi"><div class="k">Net Cashflow</div><div class="v ${net >= 0 ? "pos" : "neg"}">${fmtEur(net, 2)}</div></div>
        <div class="kpi"><div class="k">Savings Rate</div><div class="v">${savingsRate.toFixed(1)}%</div></div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h3 class="card-title">Spending by Category (30d)</h3></div>
          ${renderHorizontalBars(catBars, "#6366f1")}
        </div>
        <div class="card">
          <div class="card-head"><h3 class="card-title">Monthly Budgets & Recurring Subscriptions</h3></div>
          ${Object.entries(buckets).length
            ? Object.entries(buckets).map(([cat, b]) => {
                const pct = b.limit > 0 ? Math.min(100, (b.spent / b.limit) * 100) : 0;
                return html`
                  <div class="bar-row">
                    <div class="bar-head"><span><strong>${cat}</strong></span><span>${fmtEur(b.spent)} / ${fmtEur(b.limit)}</span></div>
                    <div class="bar-track"><div class="bar-fill ${b.spent > b.limit ? "over" : ""}" style="width:${pct.toFixed(1)}%"></div></div>
                  </div>
                `;
              })
            : html`<div class="empty">No monthly budgets set yet.</div>`}
          <div class="form-grid">
            <input placeholder="Category (e.g. Groceries)" .value=${this._budgetCat} @input=${(e: Event) => (this._budgetCat = (e.target as HTMLInputElement).value)} />
            <input type="number" placeholder="Limit EUR" .value=${this._budgetLimit} @input=${(e: Event) => (this._budgetLimit = (e.target as HTMLInputElement).value)} />
            <button class="primary" ?disabled=${this._busy || !this._budgetCat || !this._budgetLimit}
              @click=${async () => {
                if (await this._callAction({ type: "finance_hub/set_budget", category: this._budgetCat, monthly_limit: Number(this._budgetLimit) }, "Budget saved.")) {
                  this._budgetCat = ""; this._budgetLimit = "";
                }
              }}>Save Budget</button>
          </div>
          <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
          <h4 class="card-title" style="margin-bottom:8px;">Detected Subscriptions (${subs.length})</h4>
          ${subs.length
            ? subs.map((s) => html`<div class="row-item"><span>${s.name || s.merchant} <span class="pill">${s.cadence || "monthly"}</span></span><strong>${fmtEur(s.monthly_cost ?? s.amount, 2)}/mo</strong></div>`)
            : html`<div class="empty">No recurring subscriptions detected yet.</div>`}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">Transaction Ledger (${txs.length})</h3>
          <div class="filters">
            <input type="search" placeholder="Search counterparty, purpose..." .value=${this._txSearch}
              @input=${(e: Event) => (this._txSearch = (e.target as HTMLInputElement).value)} />
            <label style="font-size:0.82rem;display:flex;align-items:center;gap:6px;">
              <input type="checkbox" .checked=${this._showInternal} @change=${(e: Event) => (this._showInternal = (e.target as HTMLInputElement).checked)} />
              Show internal transfers
            </label>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Date</th><th>Counterparty</th><th>Purpose</th><th>Category</th><th class="num">Amount</th></tr></thead>
            <tbody>
              ${txs.slice(0, 100).map((t) => html`
                <tr>
                  <td>${t.date || "—"}</td>
                  <td>${t.applicant_name || t.applicant || "—"}</td>
                  <td class="sub">${String(t.purpose || "").slice(0, 80)}</td>
                  <td><span class="pill">${t.category || "Other"}</span></td>
                  <td class="num ${Number(t.amount || 0) >= 0 ? "pos" : "neg"}"><strong>${fmtEur(t.amount, 2)}</strong></td>
                </tr>
              `)}
            </tbody>
          </table>
        </div>
        <div class="form-grid" style="margin-top:14px;">
          <input placeholder="Rule keyword (e.g. rewe)" .value=${this._rulePat} @input=${(e: Event) => (this._rulePat = (e.target as HTMLInputElement).value)} />
          <input placeholder="Category (e.g. Groceries)" .value=${this._ruleCat} @input=${(e: Event) => (this._ruleCat = (e.target as HTMLInputElement).value)} />
          <button ?disabled=${this._busy || !this._rulePat || !this._ruleCat}
            @click=${async () => {
              if (await this._callAction({ type: "finance_hub/set_category_rule", pattern: this._rulePat, category: this._ruleCat }, "Category rule added.")) {
                this._rulePat = ""; this._ruleCat = "";
              }
            }}>Add Rule (${rules.length} active)</button>
        </div>
      </div>
    `;
  }

  private _renderAccounts() {
    const conns = this._snap?.connections ?? [];
    const manual = this._snap?.manual_accounts ?? [];
    const tr = this._snap?.traderepublic;

    return html`
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">Connected Institutions (${conns.length})</h3>
          <button class="primary sm" ?disabled=${this._busy} @click=${() => this._callAction({ type: "finance_hub/sync_now" }, "Hub recalculated.")}>Refresh Hub</button>
        </div>
        ${conns.length
          ? conns.map((c) => html`
              <div class="row-item">
                <span><strong>${c.title}</strong> <span class="pill">${c.type}</span></span>
                <span class="pill ${c.online ? "pos" : "warn"}">${c.online ? "Online" : "Check / Syncing"}</span>
              </div>
            `)
          : html`<div class="empty">No bank or broker connections configured yet. Add one via Settings → Devices & Services → Finance & Banking Hub.</div>`}
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h3 class="card-title">Manual & External Accounts (${manual.length})</h3></div>
          ${manual.map((m) => html`<div class="row-item"><span><strong>${m.name}</strong> <span class="pill">${m.type}</span></span><strong>${fmtEur(m.balance, 2)}</strong></div>`)}
          <div class="form-stack">
            <input placeholder="Account ID (e.g. revolut_eur)" .value=${this._maId} @input=${(e: Event) => (this._maId = (e.target as HTMLInputElement).value)} />
            <input placeholder="Display Name (e.g. Revolut)" .value=${this._maName} @input=${(e: Event) => (this._maName = (e.target as HTMLInputElement).value)} />
            <div class="form-grid" style="margin-top:0;">
              <input type="number" step="0.01" placeholder="Balance EUR" .value=${this._maBal} @input=${(e: Event) => (this._maBal = (e.target as HTMLInputElement).value)} />
              <select .value=${this._maType} @change=${(e: Event) => (this._maType = (e.target as HTMLSelectElement).value)}>
                <option value="girokonto">Girokonto</option>
                <option value="tagesgeld">Tagesgeld</option>
                <option value="festgeld">Festgeld</option>
                <option value="depot">Depot</option>
                <option value="cash">Cash</option>
                <option value="other">Other / Loan</option>
              </select>
            </div>
            <div class="form-grid" style="margin-top:0;">
              <input placeholder="Optional IBAN (for dedup)" .value=${this._maIban} @input=${(e: Event) => (this._maIban = (e.target as HTMLInputElement).value)} />
              <input placeholder="Interest % (or 'ecb')" .value=${this._maRate} @input=${(e: Event) => (this._maRate = (e.target as HTMLInputElement).value)} />
            </div>
            <button class="primary" ?disabled=${this._busy || !this._maId || !this._maName || !this._maBal}
              @click=${async () => {
                if (
                  await this._callAction(
                    {
                      type: "finance_hub/upsert_manual_account",
                      account_id: this._maId,
                      name: this._maName,
                      balance: Number(this._maBal),
                      account_type: this._maType,
                      iban: this._maIban,
                      interest_rate: this._maRate || null,
                    },
                    "Manual account saved.",
                  )
                ) {
                  this._maId = ""; this._maName = ""; this._maBal = ""; this._maIban = ""; this._maRate = "";
                }
              }}>Save Manual Account</button>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><h3 class="card-title">CSV / JSON Transaction Backfill</h3></div>
          <div class="form-stack">
            <input placeholder="Account ID (e.g. ing_giro)" .value=${this._impAcc} @input=${(e: Event) => (this._impAcc = (e.target as HTMLInputElement).value)} />
            <select .value=${this._impSrc} @change=${(e: Event) => (this._impSrc = (e.target as HTMLSelectElement).value)}>
              <option value="ing_csv">ING Germany CSV</option>
              <option value="revolut_csv">Revolut CSV</option>
              <option value="generic_csv">Generic CSV</option>
              <option value="json">JSON</option>
            </select>
            <textarea rows="5" placeholder="Paste CSV or JSON transactions..." .value=${this._impContent}
              @input=${(e: Event) => (this._impContent = (e.target as HTMLTextAreaElement).value)}></textarea>
            <button class="primary" ?disabled=${this._busy || !this._impAcc || !this._impContent}
              @click=${async () => {
                if (
                  await this._callAction(
                    {
                      type: "finance_hub/import_transactions",
                      account_id: this._impAcc,
                      source_type: this._impSrc,
                      csv_content: this._impContent,
                    },
                    "Transactions imported & deduplicated.",
                  )
                ) {
                  this._impContent = "";
                }
              }}>Import Transactions</button>
          </div>
        </div>
      </div>

      ${tr
        ? html`
            <div class="card">
              <div class="card-head">
                <h3 class="card-title">Trade Republic Native Session (${tr.phone_number || "Connected"})</h3>
                <span class="pill ${tr.keep_alive_ok ? "pos" : "warn"}">Keep-Alive: ${tr.keep_alive_ok ? "OK" : "Idle"}</span>
              </div>
              <div class="sub" style="margin-bottom:10px;">
                Exemption used: ${fmtEur(tr.exemption_used)} / ${fmtEur(tr.exemption_total)} · Savings Plans: ${tr.savings_plans_count}
              </div>
              <div class="form-grid">
                <input placeholder="Phone (+49...)" .value=${this._trPhone} @input=${(e: Event) => (this._trPhone = (e.target as HTMLInputElement).value)} />
                <input type="password" placeholder="PIN" .value=${this._trPin} @input=${(e: Event) => (this._trPin = (e.target as HTMLInputElement).value)} />
                <button ?disabled=${this._busy || !this._trPhone || !this._trPin}
                  @click=${async () => {
                    if (!this.hass) return;
                    this._busy = true; this._error = "";
                    try {
                      const res = await this.hass.callWS<{ process_id: string; required_action: string }>({
                        type: "finance_hub/tr_login_init",
                        phone_number: this._trPhone,
                        pin: this._trPin,
                      });
                      this._trProcessId = res.process_id;
                      this._trAction = res.required_action;
                      this._msg = "Approve login in Trade Republic app, then click Confirm.";
                    } catch (err) {
                      this._error = err instanceof Error ? err.message : String(err);
                    } finally {
                      this._busy = false;
                    }
                  }}>Start App Push Login</button>
              </div>
              ${this._trProcessId
                ? html`
                    <div class="form-grid">
                      <input placeholder="2FA Code (blank for App Push)" .value=${this._trCode} @input=${(e: Event) => (this._trCode = (e.target as HTMLInputElement).value)} />
                      <button class="primary" ?disabled=${this._busy}
                        @click=${async () => {
                          if (
                            await this._callAction(
                              {
                                type: "finance_hub/tr_login_verify",
                                process_id: this._trProcessId,
                                code: this._trCode,
                                phone_number: this._trPhone,
                                pin: this._trPin,
                              },
                              "Trade Republic session updated.",
                            )
                          ) {
                            this._trProcessId = ""; this._trCode = ""; this._trPin = "";
                          }
                        }}>Confirm Login (${this._trAction})</button>
                    </div>
                  `
                : ""}
              <div class="form-grid">
                <input type="password" placeholder="Fallback tr_session cookie" .value=${this._trCookie} @input=${(e: Event) => (this._trCookie = (e.target as HTMLInputElement).value)} />
                <input type="password" placeholder="Optional tr_refresh cookie" .value=${this._trRefresh} @input=${(e: Event) => (this._trRefresh = (e.target as HTMLInputElement).value)} />
                <button ?disabled=${this._busy || !this._trCookie}
                  @click=${async () => {
                    if (
                      await this._callAction(
                        { type: "finance_hub/tr_set_cookie", session_token: this._trCookie, refresh_token: this._trRefresh },
                        "Trade Republic cookie saved.",
                      )
                    ) {
                      this._trCookie = ""; this._trRefresh = "";
                    }
                  }}>Save Cookie</button>
              </div>
            </div>
          `
        : ""}
    `;
  }

  render() {
    const tabs: Array<[TabId, string]> = [
      ["overview", "Overview"],
      ["portfolio", "Portfolio & X-Ray"],
      ["cash", "Cash & Interest"],
      ["cashflow", "Cashflow & Budgets"],
      ["accounts", "Accounts & Import"],
    ];
    return html`
      <div class="wrap">
        <header>
          <div class="brand">
            <div class="brand-mark" aria-hidden="true">
              ${svg`<svg width="24" height="24" viewBox="0 0 32 32" fill="none">
                <defs>
                  <linearGradient id="fhPrism" x1="4" y1="4" x2="28" y2="28" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stop-color="#818cf8"/>
                    <stop offset="50%" stop-color="#22d3ee"/>
                    <stop offset="100%" stop-color="#34d399"/>
                  </linearGradient>
                </defs>
                <polygon points="16,2 29,16 16,30 3,16" fill="url(#fhPrism)" fill-opacity="0.22" stroke="url(#fhPrism)" stroke-width="2"/>
                <polyline points="10,20 14,15 17,18 22,11" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
              </svg>`}
            </div>
            <div>
              <h1>Finance &amp; Banking Hub</h1>
              <div class="sub">Unified Multi-Bank &amp; Portfolio Copilot</div>
            </div>
          </div>
          <nav class="nav">
            ${tabs.map(([id, label]) => html`<button class=${this._tab === id ? "active" : ""} @click=${() => (this._tab = id)}>${label}</button>`)}
          </nav>
          <button ?disabled=${this._busy} @click=${() => this._load()}>${this._busy ? "Syncing..." : "↻ Refresh"}</button>
        </header>

        ${this._error ? html`<div class="banner err">${this._error}</div>` : ""}
        ${this._msg ? html`<div class="banner ok">${this._msg}</div>` : ""}

        ${!this._snap
          ? html`<div class="card"><div class="empty">${this._busy ? "Loading Finance Copilot..." : "Waiting for Home Assistant Finance Hub..."}</div></div>`
          : this._tab === "overview"
            ? this._renderOverview()
            : this._tab === "portfolio"
              ? this._renderPortfolio()
              : this._tab === "cash"
                ? this._renderCashHub()
                : this._tab === "cashflow"
                  ? this._renderCashflow()
                  : this._renderAccounts()}
      </div>
    `;
  }
}
