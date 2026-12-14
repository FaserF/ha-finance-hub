import { LitElement, css, html, svg } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { CopilotSnapshot, HassLike, SnapshotPoint } from "../../shared/types";

const eur = (n: number): string =>
  new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR", maximumFractionDigits: 0 }).format(n || 0);

@customElement("finance-hub-panel")
export class FinTSCopilotPanel extends LitElement {
  @property({ attribute: false }) public hass?: HassLike;
  @state() private _tab: "overview" | "portfolio" | "cashflow" | "accounts" = "overview";
  @state() private _range: 7 | 30 | 90 | 365 = 90;
  @state() private _snap?: CopilotSnapshot;
  @state() private _search = "";
  @state() private _busy = false;
  @state() private _error = "";
  @state() private _msg = "";
  @state() private _trPhone = "";
  @state() private _trPin = "";
  @state() private _trCode = "";
  @state() private _trProcessId = "";
  @state() private _trAction = "DEVICE_CONFIRMATION";
  @state() private _trCookie = "";
  @state() private _trRefresh = "";

  static styles = css`
    :host { display: block; min-height: 100vh; background: var(--primary-background-color); color: var(--primary-text-color); font-family: var(--paper-font-body1_-_font-family, sans-serif); }
    .wrap { max-width: 1140px; margin: 0 auto; padding: 18px; }
    header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 16px; }
    h1 { margin: 0; font-size: 1.35rem; letter-spacing: -0.02em; }
    .nav { display: flex; flex-wrap: wrap; gap: 6px; }
    button { border: 1px solid var(--divider-color); border-radius: 10px; padding: 7px 13px; cursor: pointer; font: inherit; font-size: 0.88rem; background: var(--card-background-color); color: var(--primary-text-color); }
    button.active { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: transparent; font-weight: 600; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin-bottom: 14px; }
    .card { background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 14px; padding: 16px; margin-bottom: 14px; }
    .hero { font-size: 2rem; font-weight: 700; color: var(--primary-color); margin: 4px 0; }
    .delta { display: inline-block; font-size: 0.82rem; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: rgba(16,185,129,0.14); color: #10b981; }
    .delta.neg { background: rgba(239,68,68,0.14); color: #ef4444; }
    .k { font-size: 0.78rem; color: var(--secondary-text-color); }
    .v { font-size: 1.2rem; font-weight: 700; margin-top: 2px; }
    .pills { display: flex; gap: 6px; }
    .pills button { padding: 4px 10px; font-size: 0.78rem; }
    .bar { display: flex; height: 12px; border-radius: 999px; overflow: hidden; background: var(--secondary-background-color); margin: 10px 0; }
    table { width: 100%; border-collapse: collapse; font-size: 0.87rem; }
    th, td { text-align: left; padding: 8px; border-bottom: 1px solid var(--divider-color); }
    input { padding: 7px 11px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--secondary-background-color); color: var(--primary-text-color); }
    svg.chart { width: 100%; height: 170px; display: block; margin-top: 10px; }
    .err { color: var(--error-color, #ef4444); margin-bottom: 10px; }
  `;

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

  private async _sync(): Promise<void> {
    if (!this.hass) return;
    this._busy = true;
    try {
      await this.hass.callWS({ type: "finance_hub/sync_now" });
      await this._load();
    } finally {
      this._busy = false;
    }
  }

  private _renderChart(pts: SnapshotPoint[]) {
    const slice = pts.slice(-this._range);
    if (slice.length < 2) return html`<div class="k" style="margin-top:12px;">Not enough history snapshots yet for chart.</div>`;
    const vals = slice.map((p) => p.net_worth);
    const min = Math.min(...vals);
    const max = Math.max(...vals);
    const span = max - min || 1;
    const w = 600;
    const h = 150;
    const coords = slice.map((p, i) => `${(i / (slice.length - 1)) * w},${h - ((p.net_worth - min) / span) * (h - 16) - 8}`);
    const line = `M ${coords.join(" L ")}`;
    const area = `${line} L ${w},${h} L 0,${h} Z`;
    return svg`
      <svg class="chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
        <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--primary-color)" stop-opacity="0.35"/><stop offset="100%" stop-color="var(--primary-color)" stop-opacity="0.02"/></linearGradient></defs>
        <path d=${area} fill="url(#g)" />
        <path d=${line} fill="none" stroke="var(--primary-color)" stroke-width="2.5" />
      </svg>
    `;
  }

  private _renderOverview() {
    const p = this._snap?.portfolio;
    const pts = this._snap?.snapshots ?? [];
    const slice = pts.slice(-this._range);
    const delta = slice.length >= 2 ? slice[slice.length - 1].net_worth - slice[0].net_worth : 0;
    return html`
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
          <div>
            <div class="k">Total Net Worth</div>
            <div class="hero">${eur(p?.total_net_worth ?? 0)}</div>
            <span class="delta ${delta < 0 ? "neg" : ""}">${delta >= 0 ? "+" : ""}${eur(delta)} (${this._range}D)</span>
          </div>
          <div class="pills">
            ${([7, 30, 90, 365] as const).map((r) => html`<button class=${this._range === r ? "active" : ""} @click=${() => (this._range = r)}>${r}D</button>`)}
          </div>
        </div>
        ${this._renderChart(pts)}
      </div>
      <div class="grid">
        <div class="card"><div class="k">Depot</div><div class="v">${eur(p?.total_depot ?? 0)}</div></div>
        <div class="card"><div class="k">Cash</div><div class="v">${eur(p?.total_cash ?? 0)}</div></div>
        <div class="card"><div class="k">ETFs</div><div class="v">${eur(p?.etfs_total ?? 0)}</div></div>
        <div class="card"><div class="k">Stocks</div><div class="v">${eur(p?.stocks_total ?? 0)}</div></div>
      </div>
    `;
  }

  private _renderPortfolio() {
    const p = this._snap?.portfolio;
    const etfs = p?.etfs_total ?? 0;
    const stocks = p?.stocks_total ?? 0;
    const cash = p?.total_cash ?? 0;
    const crypto = p?.crypto_total ?? 0;
    const tot = etfs + stocks + cash + crypto || 1;
    const pos = p?.all_positions ?? [];
    return html`
      <div class="card">
        <strong>Portfolio & X-Ray Allocation</strong>
        <div class="bar">
          <div style="width:${(etfs / tot) * 100}%;background:#3b82f6;"></div>
          <div style="width:${(stocks / tot) * 100}%;background:#8b5cf6;"></div>
          <div style="width:${(cash / tot) * 100}%;background:#10b981;"></div>
          <div style="width:${(crypto / tot) * 100}%;background:#f59e0b;"></div>
        </div>
        <div class="k">ETFs ${Math.round((etfs / tot) * 100)}% · Stocks ${Math.round((stocks / tot) * 100)}% · Cash ${Math.round((cash / tot) * 100)}% · Crypto ${Math.round((crypto / tot) * 100)}%</div>
      </div>
      ${this._snap?.traderepublic
        ? html`
            <div class="grid">
              <div class="card">
                <div class="k">Trade Republic Tax Exemption</div>
                <div class="v">${eur(this._snap.traderepublic.exemption_used)} / ${eur(this._snap.traderepublic.exemption_total)}</div>
              </div>
              <div class="card">
                <div class="k">Active Savings Plans</div>
                <div class="v">${this._snap.traderepublic.savings_plans_count}</div>
              </div>
            </div>
          `
        : ""}
      <div class="card">
        <table>
          <thead><tr><th>Position</th><th>ISIN</th><th>Class</th><th>Value</th></tr></thead>
          <tbody>${pos.slice(0, 30).map((x) => html`<tr><td>${x.name ?? "—"}</td><td>${x.isin ?? "—"}</td><td>${x.asset_class ?? "—"}</td><td>${eur(x.value ?? 0)}</td></tr>`)}</tbody>
        </table>
      </div>
    `;
  }

  private _renderCashflow() {
    const a = this._snap?.analytics;
    const cats = Object.entries(a?.categories ?? {}).sort((x, y) => y[1] - x[1]);
    return html`
      <div class="grid">
        <div class="card"><div class="k">Monthly Income</div><div class="v" style="color:#10b981;">${eur(a?.monthly_income ?? 0)}</div></div>
        <div class="card"><div class="k">Monthly Expenses</div><div class="v" style="color:#ef4444;">${eur(a?.monthly_expenses ?? 0)}</div></div>
        <div class="card"><div class="k">Savings Rate</div><div class="v">${(a?.savings_rate_pct ?? 0).toFixed(1)}%</div></div>
      </div>
      <div class="card">
        <strong>Categories</strong>
        <table>
          <thead><tr><th>Category</th><th>Amount</th></tr></thead>
          <tbody>${cats.map(([k, v]) => html`<tr><td>${k}</td><td>${eur(v)}</td></tr>`)}</tbody>
        </table>
      </div>
    `;
  }

  private _renderAccounts() {
    const q = this._search.trim().toLowerCase();
    const txs = (this._snap?.transactions ?? []).filter(
      (t) => !q || (t.purpose || "").toLowerCase().includes(q) || (t.applicant || "").toLowerCase().includes(q) || (t.category || "").toLowerCase().includes(q)
    );
    const tr = this._snap?.traderepublic;
    const fmtTtl = (s?: number | null) => (s == null ? "—" : s <= 0 ? "Expired" : s >= 3600 ? `${(s / 3600).toFixed(1)}h` : `${Math.ceil(s / 60)}m`);
    return html`
      ${this._msg ? html`<div class="delta" style="margin-bottom:10px;">${this._msg}</div>` : ""}
      ${(this._snap?.connections?.length ?? 0) > 0
        ? html`
            <div class="card">
              <strong>Connected Institutions</strong>
              <div class="grid" style="margin-top:10px;margin-bottom:0;">
                ${(this._snap?.connections ?? []).map(
                  (c) => html`
                    <div style="padding:10px;border:1px solid var(--divider-color);border-radius:10px;">
                      <div class="k">${c.type.toUpperCase()}</div>
                      <div style="font-weight:600;margin:2px 0;">${c.title}</div>
                      <span class="delta ${c.online ? "" : "neg"}">${c.online ? "Online" : "Needs Attention"}</span>
                    </div>
                  `,
                )}
              </div>
            </div>
          `
        : ""}
      ${tr
        ? html`
            <div class="card">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
                <strong>Trade Republic Native Session (${tr.phone_number})</strong>
                <div class="pills">
                  <span class="delta ${tr.keep_alive_ok ? "" : "neg"}">${tr.keep_alive_ok ? "Keep-Alive OK" : tr.has_session ? "Session Loaded" : "Needs Sign-In"}</span>
                  <span class="delta">Refresh ${fmtTtl(tr.refresh_ttl)}</span>
                  <span class="delta">JWT ${fmtTtl(tr.session_ttl)}</span>
                </div>
              </div>
              ${!this._trProcessId
                ? html`
                    <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
                      <input placeholder="+49..." .value=${this._trPhone || tr.phone_number} @input=${(e: Event) => (this._trPhone = (e.target as HTMLInputElement).value)} />
                      <input type="password" placeholder="PIN (4-6 digits)" .value=${this._trPin} @input=${(e: Event) => (this._trPin = (e.target as HTMLInputElement).value)} />
                      <button class="active" @click=${this._trInit} ?disabled=${this._busy}>App Push / 2FA Sign In</button>
                      <input type="password" placeholder="or tr_session cookie" .value=${this._trCookie} @input=${(e: Event) => (this._trCookie = (e.target as HTMLInputElement).value)} />
                      <input type="password" placeholder="optional tr_refresh" .value=${this._trRefresh} @input=${(e: Event) => (this._trRefresh = (e.target as HTMLInputElement).value)} />
                      <button @click=${this._trSaveCookie} ?disabled=${this._busy}>Save Cookie</button>
                    </div>
                  `
                : html`
                    <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
                      <span class="k">${this._trAction === "AUTHENTICATOR_VERIFICATION" ? "Enter Authenticator code:" : "Approve push notification in Trade Republic app, then click I Approved:"}</span>
                      <input placeholder=${this._trAction === "AUTHENTICATOR_VERIFICATION" ? "6-digit code" : "Optional code"} .value=${this._trCode} @input=${(e: Event) => (this._trCode = (e.target as HTMLInputElement).value)} />
                      <button class="active" @click=${this._trVerify} ?disabled=${this._busy}>${this._trAction === "AUTHENTICATOR_VERIFICATION" ? "Verify Code" : "I Approved in App"}</button>
                      <button @click=${() => { this._trProcessId = ""; this._trCode = ""; }} ?disabled=${this._busy}>Cancel</button>
                    </div>
                  `}
            </div>
          `
        : ""}
      ${(this._snap?.portfolio?.deduplicated_accounts?.length ?? 0) > 0
        ? html`
            <div class="card">
              <strong>Deduplicated Sources (Auto-Merged)</strong>
              <div class="k" style="margin-top:6px;">
                ${(this._snap?.portfolio?.deduplicated_accounts ?? []).join(" · ")}
              </div>
            </div>
          `
        : ""}
      <div class="grid">
        ${(this._snap?.accounts ?? []).map((a) => html`
          <div class="card">
            <div class="k">${a.bank} · ${a.type.toUpperCase()}</div>
            <div style="font-weight:600;margin:2px 0;">${a.name}</div>
            <div class="v">${eur(a.balance)}</div>
          </div>
        `)}
      </div>
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;gap:8px;flex-wrap:wrap;">
          <strong>Transactions</strong>
          <input placeholder="Search purpose, merchant, category..." .value=${this._search} @input=${(e: Event) => (this._search = (e.target as HTMLInputElement).value)} />
        </div>
        <table>
          <thead><tr><th>Date</th><th>Counterparty</th><th>Purpose</th><th>Category</th><th>Amount</th></tr></thead>
          <tbody>${txs.slice(0, 50).map((t) => html`<tr><td>${t.date ?? ""}</td><td>${t.applicant ?? "—"}</td><td>${t.purpose ?? ""}</td><td>${t.category ?? "—"}</td><td>${eur(t.amount ?? 0)}</td></tr>`)}</tbody>
        </table>
      </div>
    `;
  }


  private async _trInit(): Promise<void> {
    const phone = (this._trPhone || this._snap?.traderepublic?.phone_number || "").trim();
    if (!this.hass || !phone || !this._trPin.trim()) return;
    this._busy = true;
    this._error = "";
    this._msg = "";
    try {
      const res = await this.hass.callWS<{ process_id: string; required_action?: string }>({
        type: "finance_hub/tr_login_init",
        phone_number: phone,
        pin: this._trPin.trim(),
      });
      this._trProcessId = res.process_id;
      this._trAction = res.required_action ?? "DEVICE_CONFIRMATION";
      this._msg = this._trAction === "AUTHENTICATOR_VERIFICATION" ? "Enter Authenticator code." : "Push sent! Approve in Trade Republic app, then click I Approved.";
    } catch (e) {
      this._error = e instanceof Error ? e.message : String(e);
    } finally {
      this._busy = false;
    }
  }

  private async _trVerify(): Promise<void> {
    if (!this.hass || !this._trProcessId) return;
    const phone = (this._trPhone || this._snap?.traderepublic?.phone_number || "").trim();
    this._busy = true;
    this._error = "";
    try {
      await this.hass.callWS({
        type: "finance_hub/tr_login_verify",
        process_id: this._trProcessId,
        code: this._trCode.trim(),
        phone_number: phone,
        pin: this._trPin.trim(),
      });
      this._trProcessId = "";
      this._trCode = "";
      this._msg = "Trade Republic session verified & saved.";
      await this._load();
    } catch (e) {
      this._error = e instanceof Error ? e.message : String(e);
    } finally {
      this._busy = false;
    }
  }

  private async _trSaveCookie(): Promise<void> {
    if (!this.hass || !this._trCookie.trim()) return;
    this._busy = true;
    this._error = "";
    try {
      await this.hass.callWS({
        type: "finance_hub/tr_set_cookie",
        session_token: this._trCookie.trim(),
        refresh_token: this._trRefresh.trim(),
      });
      this._trCookie = "";
      this._trRefresh = "";
      this._msg = "Trade Republic cookie saved.";
      await this._load();
    } catch (e) {
      this._error = e instanceof Error ? e.message : String(e);
    } finally {
      this._busy = false;
    }
  }

  protected render() {
    return html`
      <div class="wrap">
        <header>
          <h1>Finance & Banking Copilot</h1>
          <div class="nav">
            <button class=${this._tab === "overview" ? "active" : ""} @click=${() => (this._tab = "overview")}>Overview</button>
            <button class=${this._tab === "portfolio" ? "active" : ""} @click=${() => (this._tab = "portfolio")}>Portfolio & X-Ray</button>
            <button class=${this._tab === "cashflow" ? "active" : ""} @click=${() => (this._tab = "cashflow")}>Cashflow</button>
            <button class=${this._tab === "accounts" ? "active" : ""} @click=${() => (this._tab = "accounts")}>Accounts</button>
            <button @click=${this._sync} ?disabled=${this._busy}>Sync</button>
          </div>
        </header>
        ${this._error ? html`<div class="err">${this._error}</div>` : ""}
        ${this._tab === "overview" ? this._renderOverview() : ""}
        ${this._tab === "portfolio" ? this._renderPortfolio() : ""}
        ${this._tab === "cashflow" ? this._renderCashflow() : ""}
        ${this._tab === "accounts" ? this._renderAccounts() : ""}
      </div>
    `;
  }
}
